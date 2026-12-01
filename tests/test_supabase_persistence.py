"""Offline contract tests for the Supabase Data API campaign adapter."""
import unittest
import time
from collections import deque
from io import BytesIO
from urllib.error import HTTPError

from backend.persistence import AuthenticatedPrincipal
from backend.supabase_persistence import (
    DataApiResponse,
    SupabaseCampaignRepository,
    SupabaseDataApi,
    SupabasePersistenceError,
    SupabaseStorageApi,
)


OWNER = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
CAMPAIGN = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc'
AUTHORIZATION = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd'
IDEMPOTENCY = 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee'
TOKEN = 'verified-user-token-test'


class QueueApi:
    def __init__(self, *responses):
        self.responses = deque(responses)
        self.calls = []

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if not self.responses:
            raise AssertionError(f'Unexpected request: {method} {path}')
        return self.responses.popleft()


class FakeResponse:
    status = 200

    def __init__(self, body, headers=None):
        self.body = body
        self.headers = headers or {'Content-Type': 'application/json'}

    def read(self, _limit=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeOpener:
    def __init__(self):
        self.requests = []
        self.responses = deque()

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        if self.responses:
            return self.responses.popleft()
        return FakeResponse(b'[]', {'Content-Type': 'application/json'})


class ErrorOpener:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    def open(self, request, timeout):
        raise HTTPError(request.full_url, self.status, 'rejected', {}, BytesIO(self.body))


class QueueStorage:
    MAX_BYTES = SupabaseStorageApi.MAX_BYTES

    def __init__(self, content):
        self.content = content
        self.calls = []

    def upload(self, path, content, media_type):
        self.calls.append(('upload', path, content, media_type, None))

    def download(self, path, *, access_token, media_type):
        self.calls.append(('download', path, None, media_type, access_token))
        return self.content

    def delete(self, path, media_type):
        self.calls.append(('delete', path, None, media_type, None))


def principal(token=TOKEN):
    return AuthenticatedPrincipal(OWNER, 'https://project.supabase.co/auth/v1', access_token=token)


def campaign_row(campaign_id=CAMPAIGN):
    message = {'campaign_id': campaign_id, 'task_id': 'creative', 'sender': 'visual',
               'recipient': 'copy', 'kind': 'concept', 'payload': {'headline': 'For creators'},
               'message_id': 'message-1', 'timestamp': '2026-12-01T12:00:00+00:00'}
    return {
        'id': campaign_id, 'owner_id': OWNER, 'mode': 'local_fixture',
        'status': 'pending_human_approval',
        'brief': {'request': {'brand': 'Brand', 'product': 'Product', 'objective': 'Retention',
                              'audience': 'Video creators', 'duration': 7},
                  'workflow': {'revision_count': 0, 'alignment_resolved': True,
                               'strategy': {'objective': 'Retention', 'duration_days': 7,
                                            'audience': 'Video creators'}}},
        'visual_concept': {'headline': 'For creators'},
        'copy_content': {'headline': 'For creators'},
        'content_calendar': [{'day': 1}], 'created_at': '2026-12-01T12:00:00+00:00',
        'agent_messages': [{'sequence': 1, 'payload': message}],
        'campaign_approval_history': [],
    }


def completed_live_campaign(*, aligned=True):
    concept_headline = 'Creator Retention Coach'
    copy_headline = concept_headline if aligned else 'A different generated headline'
    feedback = {'revise': not aligned, 'headline': copy_headline}
    return {
        'campaign_id': CAMPAIGN, 'status': 'pending_human_approval',
        'mode': 'lyzr_api+band_rest', 'revision_count': 0,
        'alignment_resolved': aligned,
        'visual_concept': {'headline': concept_headline},
        'copy': {'headline': copy_headline, 'feedback': feedback},
        'calendar': [{'day': day} for day in range(1, 8)],
        'logs': [
            {'campaign_id': CAMPAIGN, 'message_id': 'handoff-1', 'sender': 'visual',
             'recipient': 'copy', 'kind': 'concept', 'payload': {'headline': concept_headline}},
            {'campaign_id': CAMPAIGN, 'message_id': 'handoff-2', 'sender': 'copy',
             'recipient': 'visual', 'kind': 'feedback', 'payload': feedback},
        ],
    }


class SupabasePersistenceTests(unittest.TestCase):
    def test_fixture_campaign_insert_matches_migration_columns_and_message_constraints(self):
        campaign = {
            'campaign_id': CAMPAIGN, 'status': 'pending_human_approval', 'mode': 'local_fixture',
            'brief': {'brand': 'Synthetic'}, 'visual_concept': {'headline': 'Synthetic'},
            'copy': {'headline': 'Synthetic'}, 'calendar': [{'day': 1}],
            'logs': [
                {'sender': 'visual', 'recipient': 'copy', 'kind': 'concept',
                 'payload': {'headline': 'Synthetic'}, 'message_id': 'm1'},
                {'sender': 'copy', 'recipient': 'visual', 'kind': 'feedback',
                 'payload': {'revise': False}, 'message_id': 'm2'},
            ],
        }
        api = QueueApi(DataApiResponse(201, {}, [{'id': CAMPAIGN}]),
                       DataApiResponse(201, {}, []))
        self.assertEqual(SupabaseCampaignRepository(api).create_campaign(principal(), campaign), CAMPAIGN)
        campaign_insert = api.calls[0][2]['json_body']
        message_inserts = api.calls[1][2]['json_body']
        self.assertEqual(set(campaign_insert), {
            'id', 'owner_id', 'mode', 'status', 'brief', 'visual_concept',
            'copy_content', 'content_calendar'})
        self.assertEqual(campaign_insert['mode'], 'demo')
        self.assertEqual(len(message_inserts), 2)
        for index, message in enumerate(message_inserts, 1):
            self.assertEqual(set(message), {
                'campaign_id', 'owner_id', 'sequence', 'sender', 'recipient',
                'message_type', 'payload'})
            self.assertEqual(message['sequence'], index)
            self.assertTrue(all(isinstance(message[field], str) and 1 <= len(message[field]) <= 80
                                for field in ('sender', 'recipient', 'message_type')))
            self.assertIsInstance(message['payload'], dict)

    def test_data_api_error_keeps_only_safe_upstream_status_and_code(self):
        secret_detail = 'secret row payload and SQL detail'
        body = ('{"code":"23502","message":"' + secret_detail + '"}').encode()
        api = SupabaseDataApi('https://project.supabase.co', 'publishable-test',
                              'service-secret-test', opener=ErrorOpener(400, body))
        with self.assertRaises(SupabasePersistenceError) as caught:
            api.request('POST', 'agent_messages', json_body={'payload': secret_detail})
        error = caught.exception
        self.assertEqual(error.upstream_status, 400)
        self.assertEqual(error.upstream_code, '23502')
        self.assertEqual(error.resource, 'agent_messages')
        self.assertNotIn(secret_detail, str(error))

    def test_data_api_rejects_untrusted_machine_code_for_diagnostics(self):
        body = b'{"code":"23502; secret"}'
        api = SupabaseDataApi('https://project.supabase.co', 'publishable-test',
                              'service-secret-test', opener=ErrorOpener(400, body))
        with self.assertRaises(SupabasePersistenceError) as caught:
            api.request('POST', 'campaigns', json_body={})
        self.assertIsNone(caught.exception.upstream_code)

    def test_data_api_uses_separate_user_and_server_credentials(self):
        opener = FakeOpener()
        api = SupabaseDataApi('https://project.supabase.co', 'publishable-test', 'service-secret-test', opener=opener)
        api.request('GET', 'campaigns', role='user', access_token=TOKEN)
        api.request('POST', 'campaigns', role='service', json_body={'owner_id': OWNER})
        user_request = opener.requests[0][0]
        service_request = opener.requests[1][0]
        self.assertEqual(user_request.get_header('Apikey'), 'publishable-test')
        self.assertEqual(user_request.get_header('Authorization'), f'Bearer {TOKEN}')
        self.assertEqual(service_request.get_header('Apikey'), 'service-secret-test')
        self.assertEqual(service_request.get_header('Authorization'), 'Bearer service-secret-test')
        self.assertNotIn('service-secret-test', repr(api))
        with self.assertRaises(PermissionError):
            api.request('GET', 'campaigns', role='user')

    def test_storage_upload_uses_server_key_and_download_uses_authenticated_route(self):
        opener = FakeOpener()
        api = SupabaseStorageApi('https://project.supabase.co', 'publishable-test',
                                 'server-only-test', opener=opener)
        path = f'{OWNER}/{CAMPAIGN}/dddddddd-dddd-4ddd-8ddd-dddddddddddd.zip'
        content = b'PK\\x03\\x04synthetic-zip'
        opener.responses.append(FakeResponse(b'{"Key":"campaign-artifacts/test.zip"}',
                                             {'Content-Type': 'application/json'}))
        api.upload(path, content, 'application/zip')
        opener.responses.append(FakeResponse(content, {'Content-Type': 'application/zip'}))
        downloaded = api.download(path, access_token=TOKEN, media_type='application/zip')
        self.assertEqual(downloaded, content)
        upload, download = [entry[0] for entry in opener.requests]
        self.assertIn('/storage/v1/object/campaign-artifacts/', upload.full_url)
        self.assertEqual(upload.get_header('Apikey'), 'server-only-test')
        self.assertEqual(upload.get_header('Authorization'), 'Bearer server-only-test')
        self.assertEqual(upload.get_header('X-upsert'), 'true')
        self.assertEqual(upload.data, content)
        self.assertIn('/storage/v1/object/authenticated/campaign-artifacts/', download.full_url)
        self.assertEqual(download.get_header('Apikey'), 'publishable-test')
        self.assertEqual(download.get_header('Authorization'), f'Bearer {TOKEN}')
        self.assertNotIn('server-only-test', repr(api))

    def test_storage_rejects_unscoped_paths_mismatched_types_and_oversize_objects(self):
        api = SupabaseStorageApi('https://project.supabase.co', 'publishable-test', 'server-secret')
        with self.assertRaises(ValueError):
            api.upload('../other.zip', b'x', 'application/zip')
        with self.assertRaises(ValueError):
            api.upload(f'{OWNER}/{CAMPAIGN}/dddddddd-dddd-4ddd-8ddd-dddddddddddd.zip',
                       b'x', 'image/png')
        with self.assertRaises(ValueError):
            api.upload(f'{OWNER}/{CAMPAIGN}/dddddddd-dddd-4ddd-8ddd-dddddddddddd.zip',
                       b'x' * (api.MAX_BYTES + 1), 'application/zip')

    def test_supabase_export_is_approved_metadata_scoped_and_downloaded_with_user_token(self):
        content = b'approved-synthetic-zip'
        digest = __import__('hashlib').sha256(content).hexdigest()
        from uuid import NAMESPACE_URL, uuid5
        artifact_id = str(uuid5(NAMESPACE_URL, f'campaigncrew-export:{OWNER}:{CAMPAIGN}:{digest}'))
        path = f'{OWNER}/{CAMPAIGN}/{artifact_id}.zip'
        metadata = {'id': artifact_id, 'campaign_id': CAMPAIGN, 'owner_id': OWNER,
                    'storage_path': path, 'media_type': 'application/zip',
                    'byte_length': len(content), 'sha256': digest}
        api = QueueApi(
            DataApiResponse(200, {}, [{'id': CAMPAIGN, 'status': 'approved'}]),
            DataApiResponse(200, {}, []),
            DataApiResponse(200, {}, [{'id': CAMPAIGN}]),
            DataApiResponse(201, {}, []),
            DataApiResponse(200, {}, [{'id': CAMPAIGN, 'status': 'approved'}]),
            DataApiResponse(200, {}, [metadata]),
        )
        storage = QueueStorage(content)
        repo = SupabaseCampaignRepository(api, storage)
        result_id, downloaded = repo.store_approved_export(principal(), CAMPAIGN, content)
        self.assertEqual(result_id, artifact_id)
        self.assertEqual(downloaded, content)
        self.assertEqual(storage.calls, [
            ('upload', path, content, 'application/zip', None),
            ('download', path, None, 'application/zip', TOKEN),
        ])
        self.assertEqual([call[2]['role'] for call in api.calls],
                         ['user', 'user', 'user', 'service', 'user', 'user'])
        self.assertEqual(api.calls[-1][2]['access_token'], TOKEN)

    def test_supabase_export_storage_fails_closed_before_upload_without_approval(self):
        api = QueueApi(DataApiResponse(200, {}, [{'id': CAMPAIGN, 'status': 'pending_human_approval'}]))
        storage = QueueStorage(b'not-used')
        repo = SupabaseCampaignRepository(api, storage)
        with self.assertRaises(ValueError):
            repo.store_approved_export(principal(), CAMPAIGN, b'zip')
        self.assertEqual(storage.calls, [])

    def test_campaign_reads_are_user_scoped_and_restore_messages_and_brief(self):
        api = QueueApi(DataApiResponse(200, {}, [campaign_row()]), DataApiResponse(200, {}, []))
        repo = SupabaseCampaignRepository(api)
        result = repo.get_campaign(principal(), CAMPAIGN)
        self.assertEqual(result['campaign_id'], CAMPAIGN)
        self.assertEqual(result['brief']['product'], 'Product')
        self.assertEqual(result['logs'][0]['message_id'], 'message-1')
        self.assertEqual(result['generation_state'], 'complete')
        self.assertEqual([call[2]['role'] for call in api.calls], ['user', 'user'])
        self.assertTrue(all(call[2]['access_token'] == TOKEN for call in api.calls))

    def test_owner_decision_uses_user_token_and_returns_audited_status(self):
        approved_row = campaign_row()
        approved_row['status'] = 'approved'
        approved_row['campaign_approval_history'] = [{'sequence': 1, 'actor_id': OWNER,
            'previous_status': 'pending_human_approval', 'new_status': 'approved',
            'decided_at': '2026-12-01T12:01:00+00:00'}]
        api = QueueApi(DataApiResponse(200, {}, [{'id': CAMPAIGN, 'status': 'approved'}]),
                       DataApiResponse(200, {}, [approved_row]), DataApiResponse(200, {}, []))
        result = SupabaseCampaignRepository(api).decide_campaign(principal(), CAMPAIGN, True)
        self.assertEqual(result['status'], 'approved')
        self.assertTrue(all(call[2]['role'] == 'user' for call in api.calls))
        self.assertEqual(api.calls[0][2]['access_token'], TOKEN)

    def test_live_attempt_uses_single_transaction_rpc_and_same_key_retrieves_original(self):
        existing = campaign_row(CAMPAIGN)
        draft = {'campaign_id': CAMPAIGN, 'status': 'pending_human_approval',
                 'generation_state': 'in_progress', 'brief': {'brand': 'Brand'}}
        api = QueueApi(
            DataApiResponse(200, {}, {'created': True, 'campaign_id': CAMPAIGN,
                                      'authorization_id': AUTHORIZATION, 'status': 'pending'}),
            DataApiResponse(200, {}, {'created': False, 'campaign_id': CAMPAIGN,
                                      'authorization_id': AUTHORIZATION, 'status': 'succeeded'}),
            DataApiResponse(200, {}, [existing]), DataApiResponse(200, {}, []),
        )
        repo = SupabaseCampaignRepository(api)
        args = dict(principal=principal(), campaign_id=CAMPAIGN, campaign_draft=draft,
                    authorization_id=AUTHORIZATION, idempotency_key=IDEMPOTENCY,
                    request_hash='a' * 64, expires_at=time.time() + 600)
        self.assertTrue(repo.prepare_live_attempt(**args)['created'])
        replay = repo.prepare_live_attempt(**args)
        self.assertFalse(replay['created'])
        self.assertEqual(replay['campaign']['campaign_id'], CAMPAIGN)
        self.assertEqual([call[1] for call in api.calls if call[1].startswith('rpc/')],
                         ['rpc/prepare_live_attempt', 'rpc/prepare_live_attempt'])
        self.assertTrue(all(call[2]['role'] == 'service' for call in api.calls[:2]))
        self.assertEqual(api.calls[0][2]['json_body']['p_owner_id'], OWNER)

    def test_live_completion_persists_ordered_owner_scoped_handoffs_and_alignment(self):
        for aligned in (True, False):
            with self.subTest(aligned=aligned):
                api = QueueApi(
                    DataApiResponse(200, {}, [{'id': CAMPAIGN}]),
                    DataApiResponse(201, {}, []),
                )
                campaign = completed_live_campaign(aligned=aligned)
                result = SupabaseCampaignRepository(api).complete_live_campaign(principal(), campaign)
                self.assertEqual(result['generation_state'], 'complete')
                self.assertEqual([call[1] for call in api.calls], ['campaigns', 'agent_messages'])
                self.assertEqual(api.calls[0][2]['json_body']['copy_content']['feedback']['revise'], not aligned)
                rows = api.calls[1][2]['json_body']
                self.assertEqual([row['sequence'] for row in rows], [1, 2])
                self.assertEqual([(row['sender'], row['recipient'], row['message_type']) for row in rows],
                                 [('visual', 'copy', 'concept'), ('copy', 'visual', 'feedback')])
                self.assertTrue(all(row['campaign_id'] == CAMPAIGN and row['owner_id'] == OWNER for row in rows))
                self.assertEqual(rows[0]['payload']['message_id'], 'handoff-1')
                self.assertEqual(rows[1]['payload']['message_id'], 'handoff-2')
                self.assertEqual(rows[1]['payload']['alignment_resolved'], aligned)

                # The live draft's brief contains the pre-generation false
                # placeholder; reconstruction must use the persisted outcome.
                stored = campaign_row()
                stored['mode'] = 'live'
                stored['brief']['workflow']['alignment_resolved'] = False
                stored['agent_messages'] = [
                    {'sequence': row['sequence'], 'payload': row['payload']} for row in rows
                ]
                stored['visual_concept'] = campaign['visual_concept']
                stored['copy_content'] = campaign['copy']
                stored['content_calendar'] = campaign['calendar']
                reconstructed = SupabaseCampaignRepository(QueueApi())._campaign_json(stored)
                self.assertEqual(reconstructed['alignment_resolved'], aligned)
                self.assertEqual([log['message_id'] for log in reconstructed['logs']],
                                 ['handoff-1', 'handoff-2'])

    def test_live_message_persistence_failure_is_not_reported_as_complete(self):
        api = QueueApi(
            DataApiResponse(200, {}, [{'id': CAMPAIGN}]),
            SupabasePersistenceError('message insert rejected', resource='agent_messages'),
        )

        def request(method, path, **kwargs):
            api.calls.append((method, path, kwargs))
            response = api.responses.popleft()
            if isinstance(response, Exception):
                raise response
            return response

        api.request = request
        with self.assertRaises(SupabasePersistenceError) as raised:
            SupabaseCampaignRepository(api).complete_live_campaign(
                principal(), completed_live_campaign())
        self.assertEqual(raised.exception.resource, 'agent_messages')
        self.assertEqual([call[1] for call in api.calls], ['campaigns', 'agent_messages'])

    def test_budget_reservation_is_atomic_and_fails_closed(self):
        api = QueueApi(DataApiResponse(200, {}, {'lyzr_calls_used': 1, 'band_requests_used': 0}),
                       DataApiResponse(200, {}, None))
        repo = SupabaseCampaignRepository(api)
        repo.consume_budget(principal(), AUTHORIZATION, lyzr=1)
        self.assertEqual(api.calls[0][1], 'rpc/reserve_execution_budget')
        self.assertEqual(api.calls[0][2]['json_body']['p_lyzr'], 1)
        with self.assertRaises(ValueError):
            repo.consume_budget(principal(), AUTHORIZATION, band=1)


if __name__ == '__main__':
    unittest.main()
