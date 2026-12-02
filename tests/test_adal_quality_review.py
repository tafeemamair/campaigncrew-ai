import base64
import asyncio
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend.adal_quality import (
    AdaLQualityReviewer, AdaLReviewError, _runner_environment, build_review_prompt,
    decode_event_content, reviewer_configured, reviewer_gates_enabled,
    validate_review_response,
)
from backend.adal_quality_runner import TOOL_GROUPS
from backend.adal_quality_runner import _run as run_isolated_sdk
from backend.persistence import AuthenticatedPrincipal, CampaignRepository
from backend.supabase_persistence import DataApiResponse, SupabaseCampaignRepository


OWNER_A = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
OWNER_B = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
ISSUER = 'https://campaigncrew-test.supabase.co/auth/v1'
SECRET = 'test-only-hs256-secret-for-adal-review-123456789'
REVIEW_TEXT = '''Clarity: The message is easy to follow.
Specificity: Name one concrete retention benefit.
Brand consistency: The tone fits Creator Retention Coach.
Accessibility: Keep language plain and readable.
Unsupported promises: No evidence is supplied for guaranteed gains.
Headline consistency: Align the visual headline with the copy headline.'''


def _b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b'=').decode('ascii')


def bearer(subject):
    import time
    now = int(time.time())
    header = _b64(b'{"alg":"HS256","typ":"JWT"}')
    claims = _b64(json.dumps({'iss': ISSUER, 'aud': 'authenticated', 'role': 'authenticated',
                              'sub': subject, 'iat': now, 'exp': now + 600},
                             separators=(',', ':')).encode())
    signature = hmac.new(SECRET.encode(), f'{header}.{claims}'.encode('ascii'), hashlib.sha256).digest()
    return f'Bearer {header}.{claims}.{_b64(signature)}'


def response_campaign(campaign_id=None):
    return {
        'campaign_id': campaign_id or str(uuid4()), 'status': 'pending_human_approval',
        'generation_state': 'complete', 'mode': 'local_fixture',
        'brief': {'brand': 'Creator Retention Coach', 'product': 'Creator analytics',
                  'objective': 'Improve content retention', 'audience': 'Video creators',
                  'tone': 'Helpful and professional'},
        'visual_concept': {'headline': 'Understand your audience'},
        'copy': {'headline': 'Boost your content retention today!',
                 'cta': 'Learn more', 'captions': ['Understand your audience and create better videos.'],
                 'hashtags': []},
        'calendar': [{'day': 1, 'platform': 'Instagram', 'topic': 'Retention',
                      'caption': 'Create better videos with Creator Retention Coach.'}],
        'logs': [], 'alignment_resolved': True, 'revision_count': 0,
    }


class FakeProcess:
    def __init__(self, stdout, returncode=0):
        self.stdout = stdout
        self.returncode = returncode
        self.pid = 999999
        self.communicate_calls = []

    def communicate(self, input=None, timeout=None):
        self.communicate_calls.append((input, timeout))
        return self.stdout, ''

    def poll(self):
        return self.returncode


class ReviewerUnitTests(unittest.TestCase):
    def test_disabled_by_default_and_requires_two_gates(self):
        self.assertFalse(reviewer_gates_enabled({}))
        self.assertFalse(reviewer_gates_enabled({'CAMPAIGN_ADAL_REVIEW_ENABLED': '1'}))
        self.assertTrue(reviewer_gates_enabled({'CAMPAIGN_ADAL_REVIEW_ENABLED': '1',
                                               'CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED': '1'}))
        self.assertFalse(reviewer_configured({}))

    def test_runner_disables_all_eight_sdk_tool_groups(self):
        self.assertEqual(set(TOOL_GROUPS),
                         {'Bash', 'Edit', 'Read', 'Search', 'Web', 'Image', 'Video', 'Consult'})
        self.assertEqual(len(TOOL_GROUPS), 8)

    def test_runner_passes_disabled_tools_and_denies_custom_tools_without_live_sdk(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp) / 'adal.cmd'
            runtime.touch()
            options_seen = []
            queries = []

            class Options:
                def __init__(self, **kwargs):
                    options_seen.append(kwargs)

            class Permission:
                @staticmethod
                def deny(message):
                    return ('deny', message)

            class Client:
                def __init__(self, options):
                    self.options = options

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *_args):
                    return None

                async def query(self, prompt):
                    queries.append(prompt)

                async def receive_events(self, timeout):
                    self.timeout = timeout
                    for event in ({'type': 'assistant.message.completed',
                                   'message': {'content': REVIEW_TEXT}},
                                  {'type': 'command.completed'}):
                        yield event

            sdk = types.ModuleType('adal_agent_sdk')
            sdk.AdalAgentClient = Client
            sdk.AdalAgentOptions = Options
            sdk.PermissionResult = Permission
            with patch.dict(os.environ, {'ADAL_RUNTIME_PATH': str(runtime)}), \
                 patch.dict('sys.modules', {'adal_agent_sdk': sdk}), \
                 patch('backend.adal_quality_runner.importlib.metadata.version', return_value='0.3.0'):
                result = asyncio.run(run_isolated_sdk('Synthetic offline prompt'))
            self.assertTrue(result['ok'])
            self.assertEqual(result['query_invocations'], 1)
            self.assertEqual(result['tool_invocations'], 0)
            self.assertEqual(queries, ['Synthetic offline prompt'])
            self.assertEqual(options_seen[0]['disabled_default_tools'], TOOL_GROUPS)
            self.assertEqual(options_seen[0]['model'], 'chatgpt_web-gpt-6-sol')
            self.assertEqual(options_seen[0]['permission_mode'], 'default')
            denied = asyncio.run(options_seen[0]['can_use_tool']('custom', {}, None))
            self.assertEqual(denied[0], 'deny')

    def test_prompt_contains_required_campaign_headlines_and_copy_without_tools(self):
        prompt = build_review_prompt(response_campaign())
        for text in ('Clarity', 'Specificity', 'Brand consistency', 'Accessibility',
                     'Unsupported promises', 'Headline consistency', 'visual_headline',
                     'Boost your content retention today!'):
            self.assertIn(text, prompt)
        self.assertIn('Do not use tools', prompt)
        self.assertNotIn('review_id', prompt)

    def test_decoder_prefers_completed_content_and_avoids_delta_duplication(self):
        events = [
            {'type': 'assistant.delta', 'text': 'Clarity: partial'},
            {'type': 'assistant.message.completed', 'message': {'content': REVIEW_TEXT}},
            {'type': 'command.completed'},
        ]
        content, tool, failure = decode_event_content(events)
        self.assertEqual(content, REVIEW_TEXT)
        self.assertFalse(tool)
        self.assertIsNone(failure)

    def test_decoder_uses_deltas_when_no_completed_message_and_handles_bad_events(self):
        events = [None, {'type': 'assistant.delta', 'text': REVIEW_TEXT}, {'type': 'command.completed'}]
        content, tool, failure = decode_event_content(events)
        self.assertEqual(content, REVIEW_TEXT)
        self.assertFalse(tool)
        self.assertIsNone(failure)
        self.assertEqual(decode_event_content([{'type': 'assistant.message.completed', 'message': []},
                                               {'type': 'command.completed'}]),
                         ('', False, 'malformed_response'))

    def test_decoder_rejects_tools_failures_and_missing_command_completion(self):
        self.assertEqual(decode_event_content([{'type': 'tool.started'}, {'type': 'command.completed'}]),
                         ('', True, 'tool_invocation'))
        self.assertEqual(decode_event_content([{'type': 'command.failed'}]), ('', False, 'provider_failed'))
        self.assertEqual(decode_event_content([{'type': 'assistant.delta', 'text': REVIEW_TEXT}]),
                         ('', False, 'execution_failed'))

    def test_review_response_requires_all_sections_and_bounded_content(self):
        self.assertEqual(validate_review_response(REVIEW_TEXT), REVIEW_TEXT)
        for response in ('', 'Clarity: only one check', REVIEW_TEXT + 'x' * 4001):
            with self.subTest(size=len(response)):
                with self.assertRaises(AdaLReviewError):
                    validate_review_response(response)

    def test_subprocess_receives_curated_environment_and_exactly_one_query_result(self):
        with tempfile.TemporaryDirectory() as temp:
            python = Path(temp) / 'python.exe'
            runtime = Path(temp) / 'adal.cmd'
            python.touch()
            runtime.touch()
            env = {'CAMPAIGN_ADAL_REVIEW_ENABLED': '1',
                   'CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED': '1',
                   'ADAL_PYTHON_PATH': str(python), 'ADAL_RUNTIME_PATH': str(runtime),
                   'PATH': 'runtime-path', 'USERPROFILE': 'profile-path',
                   'SUPABASE_SERVICE_ROLE_KEY': 'private-server-key',
                   'LYZR_API_KEY': 'provider-secret', 'BAND_API_KEY': 'provider-secret',
                   'OPENAI_API_KEY': 'paid-fallback-secret', 'ADAL_API_KEY': 'paid-fallback-secret'}
            process = FakeProcess(json.dumps({'ok': True, 'query_invocations': 1,
                                              'tool_invocations': 0, 'response': REVIEW_TEXT}))
            reviewer = AdaLQualityReviewer(env=env, popen=lambda *args, **kwargs: process)
            result = reviewer.review(response_campaign())
            self.assertEqual(result['status'], 'completed')
            self.assertEqual(result['query_invocations'], 1)
            self.assertEqual(result['feedback'], REVIEW_TEXT)
            call = process.communicate_calls[0]
            self.assertEqual(call[1], 420)
            self.assertEqual(json.loads(call[0]).keys(), {'prompt'})

            captured = {}
            def factory(command, **kwargs):
                captured.update(command=command, **kwargs)
                return FakeProcess(json.dumps({'ok': True, 'query_invocations': 1,
                                               'tool_invocations': 0, 'response': REVIEW_TEXT}))
            AdaLQualityReviewer(env=env, popen=factory).review(response_campaign())
            self.assertEqual(captured['env']['PATH'], 'runtime-path')
            for forbidden in ('SUPABASE_SERVICE_ROLE_KEY', 'LYZR_API_KEY', 'BAND_API_KEY',
                              'OPENAI_API_KEY', 'ADAL_API_KEY'):
                self.assertNotIn(forbidden, captured['env'])
            self.assertTrue(captured['cwd'] != str(Path(__file__).resolve().parents[1]))
            self.assertFalse(captured['shell'])
            self.assertEqual(captured['command'][-2:], ['-m', 'backend.adal_quality_runner'])

    def test_subprocess_timeout_is_not_retried(self):
        with tempfile.TemporaryDirectory() as temp:
            python = Path(temp) / 'python.exe'; python.touch()
            runtime = Path(temp) / 'adal.cmd'; runtime.touch()
            env = {'CAMPAIGN_ADAL_REVIEW_ENABLED': '1', 'CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED': '1',
                   'ADAL_PYTHON_PATH': str(python), 'ADAL_RUNTIME_PATH': str(runtime)}
            process = FakeProcess('')
            process.communicate = lambda *args, **kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired('runner', 420))
            with patch('backend.adal_quality._terminate_process_tree') as terminate:
                calls = []
                def factory(*args, **kwargs):
                    calls.append(args)
                    return process
                with self.assertRaises(AdaLReviewError) as raised:
                    AdaLQualityReviewer(env=env, popen=factory).review(response_campaign())
            self.assertEqual(raised.exception.category, 'timeout')
            self.assertEqual(len(calls), 1)
            terminate.assert_called_once_with(process)


class QualityReviewPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = CampaignRepository(Path(self.temp.name) / 'campaigns.sqlite3')
        self.principal = AuthenticatedPrincipal(OWNER_A, ISSUER)
        self.campaign = response_campaign()
        self.repo.create_campaign(self.principal, self.campaign)

    def tearDown(self):
        self.temp.cleanup()

    def test_review_result_persists_owner_scoped_and_preserves_pending_approval(self):
        review_id = str(uuid4())
        self.repo.begin_quality_review(self.principal, self.campaign['campaign_id'], review_id)
        saved = self.repo.finish_quality_review(self.principal, self.campaign['campaign_id'], review_id,
            {'status': 'completed', 'provider': 'adal_sdk', 'model': 'chatgpt_web-gpt-6-sol',
             'sdk_version': '0.3.0', 'feedback': REVIEW_TEXT,
             'query_invocations': 1, 'tool_invocations': 0})
        self.assertEqual(saved['status'], 'pending_human_approval')
        self.assertEqual(saved['quality_review']['feedback'], REVIEW_TEXT)
        self.assertEqual([entry['kind'] for entry in saved['logs']],
                         ['quality_review_started', 'quality_review_completed'])
        self.assertIsNone(self.repo.get_campaign(AuthenticatedPrincipal(OWNER_B, ISSUER),
                                                 self.campaign['campaign_id']))
        self.assertEqual(self.repo.get_campaign(self.principal, self.campaign['campaign_id'])['quality_review']['status'],
                         'completed')

    def test_review_failure_is_durable_but_never_misreported_as_complete(self):
        review_id = str(uuid4())
        self.repo.begin_quality_review(self.principal, self.campaign['campaign_id'], review_id)
        saved = self.repo.finish_quality_review(self.principal, self.campaign['campaign_id'], review_id,
                                                 {'status': 'failed', 'error_category': 'timeout'})
        self.assertEqual(saved['quality_review'], {'status': 'failed', 'review_id': review_id,
            'error_category': 'timeout', 'timestamp': saved['quality_review']['timestamp']})
        self.assertNotIn('feedback', saved['quality_review'])
        self.assertEqual(saved['status'], 'pending_human_approval')

    def test_started_review_blocks_overlap_and_unresolved_replay(self):
        review_id = str(uuid4())
        self.repo.begin_quality_review(self.principal, self.campaign['campaign_id'], review_id)
        with self.assertRaises(ValueError):
            self.repo.begin_quality_review(self.principal, self.campaign['campaign_id'], str(uuid4()))
        with self.assertRaises(ValueError):
            self.repo.finish_quality_review(self.principal, self.campaign['campaign_id'], str(uuid4()),
                                             {'status': 'completed', 'feedback': REVIEW_TEXT})

    def test_supabase_review_messages_preserve_identity_and_reconstruct_feedback(self):
        owner = OWNER_A
        campaign_id = str(uuid4())
        start_id = str(uuid4())
        start = {'kind': 'quality_review_started', 'review_id': start_id,
                 'timestamp': '2026-12-02T12:00:00+00:00'}
        completed = {'kind': 'quality_review_completed', 'status': 'completed',
                     'review_id': start_id, 'provider': 'adal_sdk', 'model': 'chatgpt_web-gpt-6-sol',
                     'sdk_version': '0.3.0', 'feedback': REVIEW_TEXT,
                     'query_invocations': 1, 'tool_invocations': 0,
                     'timestamp': '2026-12-02T12:01:00+00:00'}
        row = {'id': campaign_id, 'owner_id': owner, 'mode': 'demo', 'status': 'pending_human_approval',
               'brief': {'request': {'brand': 'CRC'}, 'workflow': {'revision_count': 0}},
               'visual_concept': {'headline': 'Visual headline'}, 'copy_content': {'headline': 'Copy headline'},
               'content_calendar': [{'day': 1}], 'created_at': '2026-12-02T12:00:00+00:00',
               'agent_messages': [{'sequence': 1, 'payload': {'kind': 'concept'}},
                                  {'sequence': 2, 'payload': start}],
               'campaign_approval_history': []}

        class Api:
            def __init__(self, responses):
                self.responses = list(responses)
                self.calls = []

            def request(self, method, path, **kwargs):
                self.calls.append((method, path, kwargs))
                response = self.responses.pop(0)
                return response

        principal = AuthenticatedPrincipal(owner, ISSUER, access_token='verified-test-token')
        api = Api([DataApiResponse(200, {}, [row]), DataApiResponse(201, {}, []),
                   DataApiResponse(200, {}, [{**row, 'agent_messages': [
                       {'sequence': 1, 'payload': {'kind': 'concept'}},
                       {'sequence': 2, 'payload': start}, {'sequence': 3, 'payload': completed}]}]),
                   DataApiResponse(200, {}, [])])
        repo = SupabaseCampaignRepository(api)
        result = repo.finish_quality_review(principal, campaign_id, start_id,
            {'status': 'completed', 'model': 'chatgpt_web-gpt-6-sol', 'sdk_version': '0.3.0',
             'feedback': REVIEW_TEXT, 'query_invocations': 1, 'tool_invocations': 0})
        self.assertEqual(result['quality_review']['feedback'], REVIEW_TEXT)
        self.assertEqual(result['status'], 'pending_human_approval')
        self.assertEqual(api.calls[1][1], 'agent_messages')
        persisted = api.calls[1][2]['json_body']
        self.assertEqual((persisted['campaign_id'], persisted['owner_id'], persisted['sequence']),
                         (campaign_id, owner, 3))
        self.assertEqual(persisted['message_type'], 'quality_review_completed')
        self.assertEqual(api.calls[1][2]['role'], 'service')
        self.assertEqual(api.calls[0][2]['role'], 'user')
        self.assertEqual(api.calls[0][2]['access_token'], 'verified-test-token')

    def test_supabase_begin_reserves_before_review_and_rejects_invalid_principal_without_request(self):
        campaign_id = str(uuid4())
        row = {'id': campaign_id, 'owner_id': OWNER_A, 'mode': 'demo', 'status': 'pending_human_approval',
               'brief': {'request': {'brand': 'CRC'}, 'workflow': {}},
               'visual_concept': {'headline': 'Visual headline'}, 'copy_content': {'headline': 'Copy headline'},
               'content_calendar': [{'day': 1}], 'agent_messages': [], 'campaign_approval_history': []}

        class Api:
            def __init__(self):
                self.calls = []
                self.responses = [DataApiResponse(200, {}, [row]), DataApiResponse(201, {}, [])]

            def request(self, method, path, **kwargs):
                self.calls.append((method, path, kwargs))
                return self.responses.pop(0)

        api = Api()
        repo = SupabaseCampaignRepository(api)
        review_id = str(uuid4())
        principal = AuthenticatedPrincipal(OWNER_A, ISSUER, access_token='verified-test-token')
        reserved = repo.begin_quality_review(principal, campaign_id, review_id)
        self.assertEqual(reserved['campaign']['quality_review']['status'], 'in_progress')
        self.assertEqual(api.calls[1][2]['json_body']['owner_id'], OWNER_A)
        self.assertEqual(api.calls[1][2]['json_body']['campaign_id'], campaign_id)
        self.assertEqual(api.calls[1][2]['json_body']['sequence'], 1)
        self.assertEqual(api.calls[1][2]['role'], 'service')
        empty_api = Api()
        invalid_repo = SupabaseCampaignRepository(empty_api)
        with self.assertRaises(PermissionError):
            invalid_repo.begin_quality_review(AuthenticatedPrincipal('not-a-uuid', ISSUER), campaign_id,
                                              str(uuid4()))
        self.assertEqual(empty_api.calls, [])


try:
    from fastapi.testclient import TestClient
    from backend.api import create_app
    from backend.auth import SupabaseTokenVerifier
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False


class _FakeReviewer:
    def __init__(self, error=None):
        self.error = error
        self.calls = 0

    def configured(self):
        return True

    def review(self, _campaign):
        self.calls += 1
        if self.error:
            raise self.error
        return {'status': 'completed', 'provider': 'adal_sdk', 'model': 'chatgpt_web-gpt-6-sol',
                'sdk_version': '0.3.0', 'feedback': REVIEW_TEXT, 'query_invocations': 1,
                'tool_invocations': 0}


@unittest.skipUnless(WEB_AVAILABLE, 'FastAPI/httpx not installed')
class QualityReviewApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {'CAMPAIGN_AUTH_ALGORITHM': 'HS256',
            'CAMPAIGN_AUTH_HS256_SECRET': SECRET, 'CAMPAIGN_AUTH_ISSUER': ISSUER,
            'CAMPAIGN_LIVE_ENABLED': '0', 'CAMPAIGN_LIVE_GATES_ACCEPTED': '0',
            'CAMPAIGN_ADAL_REVIEW_ENABLED': '0', 'CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED': '0'}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.repo = CampaignRepository(Path(self.temp.name) / 'campaigns.sqlite3')
        self.app = create_app(repository=self.repo, database_path=Path(self.temp.name) / 'campaigns.sqlite3')
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.owner = {'Authorization': bearer(OWNER_A)}
        self.other = {'Authorization': bearer(OWNER_B)}

    def create_campaign(self):
        return self.client.post('/api/campaigns', headers=self.owner, json={
            'brand': 'Creator Retention Coach', 'product': 'Creator analytics',
            'objective': 'Improve content retention', 'audience': 'Video creators',
            'tone': 'Helpful and professional', 'colors': ['#18243D'],
            'platforms': ['Instagram'], 'duration': 7}).json()

    @staticmethod
    def review_headers(base, key=None):
        return {**base, 'Idempotency-Key': key or str(uuid4())}

    def test_authenticated_success_is_advisory_and_approval_still_controls_export(self):
        reviewer = _FakeReviewer()
        self.app.state.quality_reviewer = reviewer
        campaign = self.create_campaign()
        cid = campaign['campaign_id']
        response = self.client.post(f'/api/campaigns/{cid}/quality-review',
                                    headers=self.review_headers(self.other),
                                    json={'confirm_adal_review': True})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(reviewer.calls, 0)
        response = self.client.post(f'/api/campaigns/{cid}/quality-review',
                                    headers=self.review_headers(self.owner),
                                    json={'confirm_adal_review': True})
        self.assertEqual(response.status_code, 503)  # Gates remain off despite injected test reviewer.
        self.assertEqual(reviewer.calls, 0)
        with patch.dict(os.environ, {'CAMPAIGN_ADAL_REVIEW_ENABLED': '1',
                                     'CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED': '1'}):
            status = self.client.get('/api/quality-review/status', headers=self.owner)
            self.assertTrue(status.json()['enabled'])
            review_key = str(uuid4())
            response = self.client.post(f'/api/campaigns/{cid}/quality-review',
                                        headers=self.review_headers(self.owner, review_key),
                                        json={'confirm_adal_review': True})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['quality_review']['feedback'], REVIEW_TEXT)
        self.assertEqual(response.json()['status'], 'pending_human_approval')
        self.assertEqual(reviewer.calls, 1)
        with patch.dict(os.environ, {'CAMPAIGN_ADAL_REVIEW_ENABLED': '1',
                                     'CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED': '1'}):
            replay = self.client.post(f'/api/campaigns/{cid}/quality-review',
                                      headers=self.review_headers(self.owner, review_key),
                                      json={'confirm_adal_review': True})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()['quality_review']['feedback'], REVIEW_TEXT)
        self.assertEqual(reviewer.calls, 1)
        self.assertEqual(self.client.get(f'/api/campaigns/{cid}/export', headers=self.owner).status_code, 409)
        approved = self.client.post(f'/api/campaigns/{cid}/approve', headers=self.owner,
                                    json={'approve': True})
        self.assertEqual(approved.json()['status'], 'approved')
        self.assertEqual(approved.json()['quality_review']['feedback'], REVIEW_TEXT)
        self.assertEqual(self.client.get(f'/api/campaigns/{cid}/export', headers=self.owner).status_code, 200)

    def test_disabled_by_default_and_authentication_required(self):
        self.assertEqual(self.client.get('/api/quality-review/status').status_code, 401)
        status = self.client.get('/api/quality-review/status', headers=self.owner)
        self.assertFalse(status.json()['enabled'])
        reviewer = _FakeReviewer()
        self.app.state.quality_reviewer = reviewer
        campaign = self.create_campaign()
        response = self.client.post(f"/api/campaigns/{campaign['campaign_id']}/quality-review",
                                    headers=self.review_headers(self.owner),
                                    json={'confirm_adal_review': True})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(reviewer.calls, 0)
        self.assertEqual(self.repo.get_campaign(
            AuthenticatedPrincipal(OWNER_A, ISSUER), campaign['campaign_id'])['logs'], campaign['logs'])

    def test_timeout_failure_is_persisted_without_retry_and_keeps_human_gate(self):
        reviewer = _FakeReviewer(AdaLReviewError('timeout'))
        self.app.state.quality_reviewer = reviewer
        campaign = self.create_campaign()
        cid = campaign['campaign_id']
        with patch.dict(os.environ, {'CAMPAIGN_ADAL_REVIEW_ENABLED': '1',
                                     'CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED': '1'}):
            response = self.client.post(f'/api/campaigns/{cid}/quality-review',
                                        headers=self.review_headers(self.owner),
                                        json={'confirm_adal_review': True})
        self.assertEqual(response.status_code, 503)
        self.assertIn('timeout', response.json()['detail'])
        self.assertEqual(reviewer.calls, 1)
        saved = self.client.get(f'/api/campaigns/{cid}', headers=self.owner).json()
        self.assertEqual(saved['quality_review']['status'], 'failed')
        self.assertEqual(saved['status'], 'pending_human_approval')
        self.assertNotIn('feedback', saved['quality_review'])
        self.assertEqual(self.client.get(f'/api/campaigns/{cid}/export', headers=self.owner).status_code, 409)

    def test_authentication_failure_is_persisted_without_retry(self):
        reviewer = _FakeReviewer(AdaLReviewError('authentication'))
        self.app.state.quality_reviewer = reviewer
        campaign = self.create_campaign()
        cid = campaign['campaign_id']
        with patch.dict(os.environ, {'CAMPAIGN_ADAL_REVIEW_ENABLED': '1',
                                     'CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED': '1'}):
            response = self.client.post(f'/api/campaigns/{cid}/quality-review',
                                        headers=self.review_headers(self.owner),
                                        json={'confirm_adal_review': True})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(reviewer.calls, 1)
        saved = self.client.get(f'/api/campaigns/{cid}', headers=self.owner).json()
        self.assertEqual(saved['quality_review']['error_category'], 'authentication')
        self.assertEqual(saved['status'], 'pending_human_approval')

    def test_existing_live_gate_remains_disabled_and_limits_unchanged(self):
        status = self.client.get('/api/live/status', headers=self.owner).json()
        self.assertFalse(status['enabled'])
        self.assertEqual(status['limits'], {'lyzr_calls': 2, 'band_requests': 8, 'revisions': 0})


if __name__ == '__main__':
    unittest.main()
