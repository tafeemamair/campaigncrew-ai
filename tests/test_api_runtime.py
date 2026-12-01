"""FastAPI ownership, persistence, approval and live-gate integration tests."""
import base64
import hashlib
import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend.agents import FixtureExecution
from backend.persistence import AuthenticatedPrincipal
from backend.providers import LocalTestCommunication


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
        self.room = '3fbf34b1-ce85-4d53-9388-0f7c66d60cf8'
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
            'CAMPAIGN_LIVE_ENABLED': '0',
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = create_app(database_path=self.db_path)
        self.client = TestClient(self.app)
        self.owner_headers = {'Authorization': bearer(OWNER_A)}
        self.other_headers = {'Authorization': bearer(OWNER_B)}

    def tearDown(self):
        self.client.close()
        self.temp.cleanup()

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

        reopened = TestClient(create_app(database_path=self.db_path))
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
        reopened = TestClient(create_app(database_path=self.db_path))
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get(f'/api/campaigns/{cid}', headers=self.owner_headers).json()['status'], 'rejected')
        self.assertEqual(reopened.get(f'/api/campaigns/{cid}/export', headers=self.owner_headers).status_code, 409)

    def test_fixture_demo_is_stateless_and_live_generation_stays_disabled(self):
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
        with patch.dict(os.environ, {'CAMPAIGN_LIVE_ENABLED': '1'}, clear=False), \
             patch('backend.integrated_smoke.verify_pair', return_value=None):
            body = dict(BRIEF, confirm_live_generation=True)
            idem = str(uuid4())
            headers = {**self.owner_headers, 'Idempotency-Key': idem}
            response = self.client.post('/api/live/campaigns', json=body, headers=headers)
            self.assertEqual(response.status_code, 201, response.text)
            campaign = response.json()
            self.assertEqual(campaign['generation_state'], 'complete')
            self.assertEqual(campaign['status'], 'pending_human_approval')
            self.assertEqual(campaign['revision_count'], 0)
            saved = self.app.state.repository.get_campaign_for_idempotency(
                AuthenticatedPrincipal(OWNER_A, ISSUER), idem)
            self.assertEqual(saved['lyzr_used'], 2)
            self.assertEqual(saved['band_used'], 8)
            replay = self.client.post('/api/live/campaigns', json=body, headers=headers)
            self.assertEqual(replay.status_code, 201)
            self.assertEqual(replay.json()['campaign_id'], campaign['campaign_id'])
            self.assertEqual(calls, [1])
            conflict = self.client.post('/api/live/campaigns', json=dict(BRIEF, product='Changed', confirm_live_generation=True),
                                        headers=headers)
            self.assertEqual(conflict.status_code, 409)


if __name__ == '__main__':
    unittest.main()
