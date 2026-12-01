"""FastAPI ownership, persistence, approval and live-gate integration tests."""
import base64
import copy
import hashlib
import hmac
import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from uuid import uuid4

from backend.agents import FixtureExecution
from backend.auth import AuthenticationConfigurationError
from backend.persistence import AuthenticatedCampaignWorkflow, AuthenticatedPrincipal, CampaignRepository
from backend.providers import LocalTestCommunication
from backend.supabase_persistence import (SupabaseCampaignRepository, SupabaseDataApi,
                                          SupabasePersistenceError, SupabaseStorageApi)


try:
    from fastapi.testclient import TestClient
    from backend.api import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False


SECRET = 'api-test-only-secret-012345678901234567890123'
ISSUER = 'https://campaigncrew-test.supabase.co/auth/v1'
OWNER_A = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
OWNER_B = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
BRIEF = {'brand': 'Brand', 'product': 'Product', 'objective': 'Goal',
         'audience': 'Audience', 'tone': 'Tone', 'colors': ['#123456'],
         'platforms': ['Instagram'], 'duration': 3}


def _b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b'=').decode('ascii')


def bearer(subject=OWNER_A):
    now = int(time.time())
    header = _b64(b'{"alg":"HS256","typ":"JWT"}')
    claims = _b64(json.dumps({'iss': ISSUER, 'aud': 'authenticated', 'role': 'authenticated',
                             'sub': subject, 'iat': now, 'exp': now + 600},
                            separators=(',', ':')).encode())
    signature = hmac.new(SECRET.encode(), f'{header}.{claims}'.encode('ascii'), hashlib.sha256).digest()
    return f'Bearer {header}.{claims}.{_b64(signature)}'


class _LiveExecution:
    mode = 'lyzr_api'
    key = 'fixture-provider-key-never-real'
    user_id = 'fixture-user-id'

    def __init__(self, evidence):
        self.evidence = evidence
        self.operation_count = 0

    def execute(self, agent, brief, context):
        self.operation_count += 1
        self.evidence({'provider': 'lyzr', 'event': 'request_started', 'index': self.operation_count})
        return FixtureExecution().execute(agent, brief, context)


class _LiveCommunication(LocalTestCommunication):
    mode = 'band_rest'

    def __init__(self, evidence):
        super().__init__()
        self.evidence = evidence
        self.operation_count = 0
        self.remaining = 8
        self.polls = 1
        self.timeout = 10
        self.pending = []
        self.active = None
        self.keys = {'visual': 'fixture-band-visual-key', 'copy': 'fixture-band-copy-key'}
        self.room = '00000000-0000-4000-8000-000000000001'
        from backend.band import AGENTS
        self.agents = AGENTS

    def _use(self):
        self.operation_count += 1
        self.remaining -= 1
        self.evidence({'provider': 'band', 'event': 'request_started', 'index': self.operation_count})

    def send(self, message):
        self._use()
        self.pending.append(message)

    def receive(self, campaign_id, recipient):
        self._use()
        self._use()
        for index, message in enumerate(self.pending):
            if message.campaign_id == campaign_id and message.recipient == recipient:
                self.active = (recipient, message)
                return self.pending.pop(index)
        raise LookupError('No matching fixture handoff')

    def complete(self):
        if self.active:
            self._use()
            self.active = None


class _SupabaseExportRepository(SupabaseCampaignRepository):
    def __init__(self, campaign):
        super().__init__(None, None)
        self.campaign = campaign
        self.stored = []

    def get_campaign(self, principal, campaign_id):
        if principal.subject != OWNER_A or campaign_id != self.campaign['campaign_id']:
            return None
        return self.campaign

    def store_approved_export(self, principal, campaign_id, content):
        if self.campaign['status'] != 'approved':
            raise ValueError('Human approval is required before export storage')
        self.stored.append((principal.subject, campaign_id, content))
        return 'dddddddd-dddd-4ddd-8ddd-dddddddddddd', content


class _MockHttpResponse:
    def __init__(self, body=b'', status=200, headers=None):
        self.body = body
        self.status = status
        self.headers = headers or {'Content-Type': 'application/json'}

    def read(self, _limit=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _MockSupabaseHttpTransport:
    """Small owner-aware PostgREST/Storage stand-in for the real HTTP adapters."""

    def __init__(self):
        self.campaigns = {}
        self.messages = []
        self.approvals = []
        self.artifacts = {}
        self.objects = {}
        self.requests = []

    @staticmethod
    def _subject(request):
        authorization = request.get_header('Authorization') or ''
        token = authorization.removeprefix('Bearer ')
        if token == 'service-secret-test':
            return None
        try:
            payload = token.split('.')[1]
            payload += '=' * (-len(payload) % 4)
            return json.loads(base64.urlsafe_b64decode(payload)).get('sub')
        except (IndexError, ValueError, json.JSONDecodeError):
            return None

    @staticmethod
    def _filters(query):
        return {key: values[-1] for key, values in parse_qs(query, keep_blank_values=True).items()}

    @staticmethod
    def _matches(row, filters):
        for key in ('id', 'owner_id', 'campaign_id', 'status'):
            condition = filters.get(key)
            if condition and condition.startswith('eq.') and row.get(key) != condition[3:]:
                return False
        return True

    def _json_response(self, data, status=200, headers=None):
        combined = {'Content-Type': 'application/json', **(headers or {})}
        body = json.dumps(data, separators=(',', ':')).encode() if data is not None else b''
        return _MockHttpResponse(body, status, combined)

    def open(self, request, timeout):
        parsed = urlsplit(request.full_url)
        method = request.get_method()
        auth = request.get_header('Authorization') or ''
        subject = self._subject(request)
        self.requests.append((method, parsed.path, subject, auth))
        if '/storage/v1/object/' in parsed.path:
            parts = parsed.path.split('/storage/v1/object/', 1)[1].split('/')
            if parts[0] == 'authenticated':
                parts = parts[1:]
            bucket, *path_parts = parts
            path = '/'.join(path_parts)
            if bucket != 'campaign-artifacts':
                raise AssertionError('Unexpected mock Storage bucket')
            if method == 'POST':
                self.objects[path] = request.data
                return _MockHttpResponse(b'{"Key":"synthetic"}', status=200)
            if method == 'GET':
                content = self.objects.get(path)
                if content is None:
                    raise AssertionError('Mock Storage object not found')
                return _MockHttpResponse(content, status=200,
                                         headers={'Content-Type': request.get_header('Accept') or 'application/octet-stream'})
            if method == 'DELETE':
                self.objects.pop(path, None)
                return _MockHttpResponse(b'', status=200)
            raise AssertionError(f'Unexpected Storage method {method}')

        if request.get_header('Apikey') not in ('publishable-test-key', 'service-secret-test'):
            raise AssertionError('Unexpected Data API key')
        resource = parsed.path.rsplit('/', 1)[-1]
        filters = self._filters(parsed.query)
        body = json.loads(request.data) if request.data else None

        if resource == 'campaigns' and method == 'POST':
            row = dict(body, created_at=datetime.now(timezone.utc).isoformat())
            self.campaigns[row['id']] = row
            return self._json_response([row], 201)
        if resource == 'agent_messages' and method == 'POST':
            for item in body:
                self.messages.append(dict(item, id=f'message-{len(self.messages) + 1}',
                                          created_at=datetime.now(timezone.utc).isoformat()))
            return self._json_response([], 201)
        if resource == 'campaign_artifacts' and method == 'POST':
            row = dict(body, created_at=datetime.now(timezone.utc).isoformat())
            self.artifacts[row['id']] = row
            return self._json_response([], 201)

        if resource == 'campaigns' and method == 'PATCH':
            updated = []
            for row in self.campaigns.values():
                if (subject == row['owner_id'] and self._matches(row, filters)
                        and row['status'] == 'pending_human_approval'):
                    old_status = row['status']
                    row['status'] = body['status']
                    self.approvals.append({
                        'campaign_id': row['id'], 'owner_id': row['owner_id'],
                        'actor_id': subject, 'previous_status': old_status,
                        'new_status': row['status'], 'reason': None,
                        'decided_at': datetime.now(timezone.utc).isoformat(),
                    })
                    updated.append({'id': row['id'], 'status': row['status']})
            return self._json_response(updated, 200)

        if method != 'GET':
            raise AssertionError(f'Unexpected mock Data API operation {method} {resource}')
        if resource == 'campaigns':
            rows = [copy.deepcopy(row) for row in self.campaigns.values()
                    if subject == row['owner_id'] and self._matches(row, filters)]
            select = filters.get('select', '')
            for row in rows:
                if 'agent_messages(' in select:
                    row['agent_messages'] = [copy.deepcopy(item) for item in self.messages
                                             if item['campaign_id'] == row['id'] and item['owner_id'] == subject]
                if 'campaign_approval_history(' in select:
                    row['campaign_approval_history'] = [copy.deepcopy(item) for item in self.approvals
                                                        if item['campaign_id'] == row['id'] and item['owner_id'] == subject]
            if request.get_header('Range') == '0-0':
                return self._json_response(rows[:1], 206,
                    {'Content-Range': f'0-0/{len(rows)}'})
            offset = int(filters.get('offset', '0'))
            limit = int(filters.get('limit', str(len(rows) or 1)))
            return self._json_response(rows[offset:offset + limit])
        if resource == 'execution_requests':
            return self._json_response([])
        if resource == 'campaign_approval_history':
            rows = [copy.deepcopy(row) for row in self.approvals
                    if subject == row['owner_id'] and self._matches(row, filters)]
            return self._json_response(rows)
        if resource == 'campaign_artifacts':
            rows = [copy.deepcopy(row) for row in self.artifacts.values()
                    if subject == row['owner_id'] and self._matches(row, filters)]
            return self._json_response(rows)
        raise AssertionError(f'Unexpected mock Data API resource {resource}')


@unittest.skipUnless(WEB_AVAILABLE, 'FastAPI/httpx not installed')
class ApiRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'api.sqlite3'
        self.env = patch.dict(os.environ, {
            'CAMPAIGN_AUTH_ALGORITHM': 'HS256',
            'CAMPAIGN_AUTH_HS256_SECRET': SECRET,
            'CAMPAIGN_AUTH_ISSUER': ISSUER,
            'CAMPAIGN_DB_PATH': str(self.db_path),
            'CAMPAIGN_PERSISTENCE_BACKEND': 'sqlite',
            'CAMPAIGN_LIVE_ENABLED': '0',
            'CAMPAIGN_LIVE_GATES_ACCEPTED': '0',
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.repository = CampaignRepository(self.db_path)
        self.app = create_app(repository=self.repository, database_path=self.db_path)
        self.client = TestClient(self.app)
        self.owner_headers = {'Authorization': bearer(OWNER_A)}
        self.other_headers = {'Authorization': bearer(OWNER_B)}

    def tearDown(self):
        self.client.close()
        self.temp.cleanup()

    def test_verifier_503_logs_only_sanitized_failure_category(self):
        error = AuthenticationConfigurationError(
            'Supabase signing-key endpoint response is invalid',
            category='jwks_http_error', upstream_status=503)
        with patch('backend.api.SupabaseTokenVerifier.from_environment', side_effect=error):
            with self.assertLogs('backend.api', level='ERROR') as captured:
                response = self.client.get('/api/campaigns', headers=self.owner_headers)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['detail'], 'Authentication verification is not configured')
        log_text = '\n'.join(captured.output)
        self.assertIn('category=jwks_http_error upstream_status=503', log_text)
        self.assertNotIn('signing-key endpoint response is invalid', log_text)
        self.assertNotIn(SECRET, log_text)

    def test_campaign_persistence_500_logs_only_sanitized_upstream_category(self):
        class FailingRepository:
            @staticmethod
            def _principal(principal):
                return CampaignRepository._principal(principal)

            def create_campaign(self, _principal, _campaign):
                raise SupabasePersistenceError(
                    'Supabase Data API rejected the request (400)',
                    upstream_status=400, upstream_code='23502', resource='agent_messages')

        self.app.state.repository = FailingRepository()
        with self.assertLogs('backend.api', level='ERROR') as captured:
            response = self.client.post('/api/campaigns', json=BRIEF, headers=self.owner_headers)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()['detail'], 'Campaign persistence failed')
        log_text = '\n'.join(captured.output)
        self.assertIn('resource=agent_messages upstream_status=400 upstream_code=23502', log_text)
        self.assertNotIn('service-secret', log_text)

    def test_supabase_repository_rejects_invalid_principal_before_http(self):
        transport = _MockSupabaseHttpTransport()
        repository = SupabaseCampaignRepository(
            SupabaseDataApi('https://project.supabase.co', 'publishable-test-key',
                            'service-secret-test', opener=transport),
            SupabaseStorageApi('https://project.supabase.co', 'publishable-test-key',
                               'service-secret-test', opener=transport))
        invalid = AuthenticatedPrincipal('not-a-uuid', ISSUER, access_token='invalid-token')
        with self.assertRaises(PermissionError):
            AuthenticatedCampaignWorkflow(repository, FixtureExecution, LocalTestCommunication).create(
                invalid, BRIEF)
        self.assertEqual(transport.requests, [])

    def test_authenticated_workflow_with_supabase_repository_over_mock_http(self):
        transport = _MockSupabaseHttpTransport()
        repository = SupabaseCampaignRepository(
            SupabaseDataApi('https://project.supabase.co', 'publishable-test-key',
                            'service-secret-test', opener=transport),
            SupabaseStorageApi('https://project.supabase.co', 'publishable-test-key',
                               'service-secret-test', opener=transport))
        self.app.state.repository = repository

        created = self.client.post('/api/campaigns', json=BRIEF, headers=self.owner_headers)
        self.assertEqual(created.status_code, 201, created.text)
        campaign_id = created.json()['campaign_id']
        self.assertEqual(created.json()['status'], 'pending_human_approval')
        self.assertEqual(len(created.json()['logs']), 4)

        retrieved = self.client.get(f'/api/campaigns/{campaign_id}', headers=self.owner_headers)
        self.assertEqual(retrieved.status_code, 200)
        self.assertEqual(retrieved.json()['campaign_id'], campaign_id)
        self.assertEqual(len(retrieved.json()['logs']), 4)
        collaboration = self.client.get(f'/api/campaigns/{campaign_id}/logs', headers=self.owner_headers)
        self.assertEqual(collaboration.status_code, 200)
        self.assertEqual([message['kind'] for message in collaboration.json()],
                         ['concept', 'feedback', 'concept', 'feedback'])
        owner_history = self.client.get('/api/campaigns', headers=self.owner_headers)
        self.assertEqual(owner_history.status_code, 200)
        self.assertEqual(owner_history.json()['total'], 1)
        self.assertEqual(owner_history.json()['items'][0]['campaign_id'], campaign_id)
        self.assertEqual(self.client.get('/api/campaigns', headers=self.other_headers).json()['total'], 0)
        self.assertEqual(self.client.get(f'/api/campaigns/{campaign_id}',
                                         headers=self.other_headers).status_code, 404)

        self.assertEqual(self.client.get(f'/api/campaigns/{campaign_id}/export',
                                         headers=self.owner_headers).status_code, 409)
        self.assertEqual(transport.objects, {})
        self.assertEqual(transport.artifacts, {})
        self.assertEqual(self.client.post(f'/api/campaigns/{campaign_id}/approve',
                                          json={'approve': False}, headers=self.other_headers).status_code, 404)
        rejected = self.client.post(f'/api/campaigns/{campaign_id}/approve',
                                    json={'approve': False}, headers=self.owner_headers)
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()['status'], 'rejected')
        reject_history = self.client.get(f'/api/campaigns/{campaign_id}/approvals',
                                         headers=self.owner_headers)
        self.assertEqual(reject_history.json()[0]['new_status'], 'rejected')
        self.assertEqual(self.client.get(f'/api/campaigns/{campaign_id}/export',
                                         headers=self.owner_headers).status_code, 409)
        self.assertEqual(transport.objects, {})

        second = self.client.post('/api/campaigns', json=BRIEF, headers=self.owner_headers)
        self.assertEqual(second.status_code, 201, second.text)
        approved_id = second.json()['campaign_id']
        approved = self.client.post(f'/api/campaigns/{approved_id}/approve',
                                    json={'approve': True}, headers=self.owner_headers)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()['status'], 'approved')
        approve_history = self.client.get(f'/api/campaigns/{approved_id}/approvals',
                                          headers=self.owner_headers)
        self.assertEqual(approve_history.json()[0]['new_status'], 'approved')
        exported = self.client.get(f'/api/campaigns/{approved_id}/export', headers=self.owner_headers)
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertEqual(exported.headers['content-type'], 'application/zip')
        self.assertIn('x-campaign-artifact-id', exported.headers)
        with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
            exported_campaign = json.loads(archive.read('campaign.json'))
        self.assertEqual(len(exported_campaign['logs']), 4)
        self.assertEqual([message['kind'] for message in exported_campaign['logs']],
                         ['concept', 'feedback', 'concept', 'feedback'])
        self.assertEqual(len(transport.artifacts), 1)
        self.assertEqual(len(transport.objects), 1)
        self.assertTrue(any(method == 'POST' and '/storage/v1/object/campaign-artifacts/' in path
                            and authorization == 'Bearer service-secret-test'
                            for method, path, _subject, authorization in transport.requests))
        self.assertTrue(any(method == 'GET' and '/storage/v1/object/authenticated/campaign-artifacts/' in path
                            and subject == OWNER_A and authorization.startswith('Bearer ')
                            for method, path, subject, authorization in transport.requests))

    def test_persistent_owner_scoped_history_approval_and_export(self):
        self.assertEqual(self.client.get('/api/campaigns').status_code, 401)
        forged_owner = self.client.post('/api/campaigns', json=dict(BRIEF, owner_id=OWNER_B), headers=self.owner_headers)
        self.assertEqual(forged_owner.status_code, 422)
        response = self.client.post('/api/campaigns', json=BRIEF, headers=self.owner_headers)
        self.assertEqual(response.status_code, 201)
        campaign = response.json()
        cid = campaign['campaign_id']
        self.assertEqual(self.client.get(f'/api/campaigns/{cid}', headers=self.other_headers).status_code, 404)
        self.assertEqual(self.client.get('/api/campaigns', headers=self.other_headers).json()['total'], 0)
        self.assertEqual(self.client.get(f'/api/campaigns/{cid}/export', headers=self.owner_headers).status_code, 409)

        decision = self.client.post(f'/api/campaigns/{cid}/approve', json={'approve': True},
                                    headers=self.owner_headers)
        self.assertEqual(decision.status_code, 200)
        self.assertEqual(self.client.get(f'/api/campaigns/{cid}/approvals', headers=self.owner_headers).json()[0]['actor_id'], OWNER_A)
        self.assertEqual(self.client.post(f'/api/campaigns/{cid}/approve', json={'approve': False},
                                          headers=self.owner_headers).status_code, 409)

        reopened = TestClient(create_app(repository=CampaignRepository(self.db_path), database_path=self.db_path))
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get(f'/api/campaigns/{cid}', headers=self.owner_headers).json()['status'], 'approved')
        exported = reopened.get(f'/api/campaigns/{cid}/export', headers=self.owner_headers)
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(exported.headers['content-type'], 'application/zip')
        self.assertEqual(exported.headers['cache-control'], 'private, no-store')

    def test_rejection_is_durable_and_cannot_export(self):
        cid = self.client.post('/api/campaigns', json=BRIEF, headers=self.owner_headers).json()['campaign_id']
        self.assertEqual(self.client.post(f'/api/campaigns/{cid}/approve', json={'approve': False},
                                          headers=self.owner_headers).json()['status'], 'rejected')
        reopened = TestClient(create_app(repository=CampaignRepository(self.db_path), database_path=self.db_path))
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get(f'/api/campaigns/{cid}', headers=self.owner_headers).json()['status'], 'rejected')
        self.assertEqual(reopened.get(f'/api/campaigns/{cid}/export', headers=self.owner_headers).status_code, 409)

    def test_supabase_export_route_stores_only_approved_owner_artifacts(self):
        campaign = self.client.post('/api/campaigns', json=BRIEF, headers=self.owner_headers).json()
        campaign['status'] = 'approved'
        supabase_repository = _SupabaseExportRepository(campaign)
        self.app.state.repository = supabase_repository

        owner_export = self.client.get(
            f"/api/campaigns/{campaign['campaign_id']}/export", headers=self.owner_headers)
        self.assertEqual(owner_export.status_code, 200)
        self.assertEqual(owner_export.headers['content-type'], 'application/zip')
        self.assertEqual(owner_export.headers['x-campaign-artifact-id'],
                         'dddddddd-dddd-4ddd-8ddd-dddddddddddd')
        self.assertEqual(len(supabase_repository.stored), 1)

        other_export = self.client.get(
            f"/api/campaigns/{campaign['campaign_id']}/export", headers=self.other_headers)
        self.assertEqual(other_export.status_code, 404)
        self.assertEqual(len(supabase_repository.stored), 1)

    def test_fixture_demo_is_stateless_and_live_generation_stays_disabled(self):
        self.assertEqual(self.client.get('/api/live/status').status_code, 401)
        status = self.client.get('/api/live/status', headers=self.owner_headers)
        self.assertEqual(status.status_code, 200)
        self.assertFalse(status.json()['enabled'])
        self.assertEqual(status.json()['limits'], {'lyzr_calls': 2, 'band_requests': 8, 'revisions': 0})
        with patch.dict(os.environ, {'CAMPAIGN_LIVE_ENABLED': '1',
                                     'CAMPAIGN_LIVE_GATES_ACCEPTED': '1',
                                     'CAMPAIGN_PERSISTENCE_BACKEND': 'supabase',
                                     'SUPABASE_URL': 'file:///unexpected',
                                     'SUPABASE_PUBLISHABLE_KEY': 'publishable-test-key',
                                     'SUPABASE_SERVICE_ROLE_KEY': 'server-only-test-key'}, clear=False):
            self.assertFalse(self.client.get('/api/live/status', headers=self.owner_headers).json()['enabled'])
            self.assertFalse(self.client.get('/health').json()['live_generation_enabled'])
        demo = self.client.post('/api/demo/campaigns', json=BRIEF)
        self.assertEqual(demo.status_code, 201)
        self.assertEqual(demo.json()['mode'], 'local_fixture')
        self.assertEqual(self.client.get('/api/campaigns', headers=self.owner_headers).json()['total'], 0)
        live_body = dict(BRIEF, confirm_live_generation=True)
        called = []
        self.app.state.live_provider_factory = lambda evidence: called.append(True)
        self.assertEqual(self.client.post('/api/live/campaigns', json=live_body,
            headers={**self.owner_headers, 'Idempotency-Key': str(uuid4())}).status_code, 503)
        self.assertEqual(called, [])

    def test_mocked_live_workflow_persists_budgets_and_never_replays_idempotency(self):
        calls = []
        def factory(evidence):
            calls.append(1)
            return _LiveExecution(evidence), _LiveCommunication(evidence)
        self.app.state.live_provider_factory = factory
        with patch.dict(os.environ, {'CAMPAIGN_LIVE_ENABLED': '1',
                                     'CAMPAIGN_LIVE_GATES_ACCEPTED': '1',
                                     'CAMPAIGN_PERSISTENCE_BACKEND': 'supabase',
                                     'SUPABASE_URL': 'https://example.supabase.co',
                                     'SUPABASE_PUBLISHABLE_KEY': 'publishable-test-key',
                                     'SUPABASE_SERVICE_ROLE_KEY': 'server-only-test-key'}, clear=False), \
             patch('backend.integrated_smoke.verify_pair', return_value=None):
            self.assertTrue(self.client.get('/api/live/status', headers=self.owner_headers).json()['enabled'])
            self.assertTrue(self.client.get('/health').json()['live_generation_enabled'])
            body = dict(BRIEF, confirm_live_generation=True)
            idem = str(uuid4())
            headers = {**self.owner_headers, 'Idempotency-Key': idem}
            response = self.client.post('/api/live/campaigns', json=body, headers=headers)
            self.assertEqual(response.status_code, 201, response.text)
            campaign = response.json()
            self.assertEqual(campaign['generation_state'], 'complete')
            self.assertEqual(campaign['status'], 'pending_human_approval')
            self.assertEqual(campaign['revision_count'], 0)
            self.assertEqual(len(campaign['logs']), 2)
            self.assertFalse(campaign['alignment_resolved'])
            saved = self.app.state.repository.get_campaign_for_idempotency(
                AuthenticatedPrincipal(OWNER_A, ISSUER), idem)
            self.assertEqual(saved['lyzr_used'], 2)
            self.assertEqual(saved['band_used'], 8)
            replay = self.client.post('/api/live/campaigns', json=body, headers=headers)
            self.assertEqual(replay.status_code, 201)
            self.assertEqual(replay.json()['campaign_id'], campaign['campaign_id'])
            self.assertEqual(replay.json()['logs'], campaign['logs'])
            self.assertEqual(replay.json()['alignment_resolved'], campaign['alignment_resolved'])
            self.assertEqual(calls, [1])
            conflict = self.client.post('/api/live/campaigns', json=dict(BRIEF, product='Changed', confirm_live_generation=True),
                                        headers=headers)
            self.assertEqual(conflict.status_code, 409)

    def test_live_timeout_becomes_uncertain_and_blocks_new_attempts(self):
        class TimeoutExecution:
            mode = 'lyzr_api'
            key = 'fixture-provider-key-never-real'
            user_id = 'fixture-user-id'
            operation_count = 0

            def __init__(self, evidence):
                self.evidence = evidence

            def execute(self, agent, brief, context):
                self.operation_count += 1
                self.evidence({'provider': 'lyzr', 'event': 'request_started', 'index': self.operation_count})
                raise TimeoutError('fixture timeout after request start')

        calls = []
        self.app.state.live_provider_factory = lambda evidence: (
            calls.append(1) or TimeoutExecution(evidence), _LiveCommunication(evidence))
        with patch.dict(os.environ, {'CAMPAIGN_LIVE_ENABLED': '1',
                                     'CAMPAIGN_LIVE_GATES_ACCEPTED': '1',
                                     'CAMPAIGN_PERSISTENCE_BACKEND': 'supabase',
                                     'SUPABASE_URL': 'https://example.supabase.co',
                                     'SUPABASE_PUBLISHABLE_KEY': 'publishable-test-key',
                                     'SUPABASE_SERVICE_ROLE_KEY': 'server-only-test-key'}, clear=False), \
             patch('backend.integrated_smoke.verify_pair', return_value=None):
            idem = str(uuid4())
            headers = {**self.owner_headers, 'Idempotency-Key': idem}
            body = dict(BRIEF, confirm_live_generation=True)
            response = self.client.post('/api/live/campaigns', json=body, headers=headers)
            self.assertEqual(response.status_code, 502)
            saved = self.repository.get_campaign_for_idempotency(
                AuthenticatedPrincipal(OWNER_A, ISSUER), idem)
            self.assertEqual(saved['status'], 'result_read_uncertain')
            self.assertEqual(saved['lyzr_used'], 1)
            self.assertEqual(self.client.post('/api/live/campaigns', json=body, headers=headers).status_code, 409)
            new_key = {**self.owner_headers, 'Idempotency-Key': str(uuid4())}
            self.assertEqual(self.client.post('/api/live/campaigns', json=body, headers=new_key).status_code, 409)
            self.assertEqual(calls, [1])

    def test_live_handoff_persistence_failure_cannot_succeed_or_replay(self):
        calls = []
        def factory(evidence):
            calls.append(1)
            return _LiveExecution(evidence), _LiveCommunication(evidence)
        self.app.state.live_provider_factory = factory
        with patch.dict(os.environ, {'CAMPAIGN_LIVE_ENABLED': '1',
                                     'CAMPAIGN_LIVE_GATES_ACCEPTED': '1',
                                     'CAMPAIGN_PERSISTENCE_BACKEND': 'supabase',
                                     'SUPABASE_URL': 'https://example.supabase.co',
                                     'SUPABASE_PUBLISHABLE_KEY': 'publishable-test-key',
                                     'SUPABASE_SERVICE_ROLE_KEY': 'server-only-test-key'}, clear=False), \
             patch('backend.integrated_smoke.verify_pair', return_value=None), \
             patch.object(self.repository, 'complete_live_campaign',
                          side_effect=SupabasePersistenceError(
                              'message persistence unavailable', resource='agent_messages')):
            idem = str(uuid4())
            headers = {**self.owner_headers, 'Idempotency-Key': idem}
            body = dict(BRIEF, confirm_live_generation=True)
            response = self.client.post('/api/live/campaigns', json=body, headers=headers)
            self.assertEqual(response.status_code, 502)
            attempt = self.repository.get_campaign_for_idempotency(
                AuthenticatedPrincipal(OWNER_A, ISSUER), idem)
            self.assertEqual(attempt['status'], 'result_read_uncertain')
            self.assertEqual((attempt['lyzr_used'], attempt['band_used']), (2, 8))
            replay = self.client.post('/api/live/campaigns', json=body, headers=headers)
            self.assertEqual(replay.status_code, 409)
            self.assertEqual(calls, [1])

    def test_live_persistence_failure_stops_before_provider_factory(self):
        calls = []
        self.app.state.live_provider_factory = lambda evidence: calls.append(True)
        with patch.dict(os.environ, {'CAMPAIGN_LIVE_ENABLED': '1',
                                     'CAMPAIGN_LIVE_GATES_ACCEPTED': '1',
                                     'CAMPAIGN_PERSISTENCE_BACKEND': 'supabase',
                                     'SUPABASE_URL': 'https://example.supabase.co',
                                     'SUPABASE_PUBLISHABLE_KEY': 'publishable-test-key',
                                     'SUPABASE_SERVICE_ROLE_KEY': 'server-only-test-key'}, clear=False), \
             patch.object(self.repository, 'prepare_live_attempt', side_effect=SupabasePersistenceError('offline')):
            response = self.client.post('/api/live/campaigns', json=dict(BRIEF, confirm_live_generation=True),
                headers={**self.owner_headers, 'Idempotency-Key': str(uuid4())})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
