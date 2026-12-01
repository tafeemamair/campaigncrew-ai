import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from backend.agents import FixtureExecution
from backend.models import Brief
from backend.persistence import AuthenticatedCampaignWorkflow, AuthenticatedPrincipal, CampaignRepository
from backend.providers import LocalTestCommunication


class CampaignPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'campaigns.sqlite3'
        self.repo = CampaignRepository(self.path)
        self.owner = AuthenticatedPrincipal('user-owner-a', 'https://identity.example.test')
        self.other = AuthenticatedPrincipal('user-owner-b', 'https://identity.example.test')

    def tearDown(self):
        self.temp.cleanup()

    def create_campaign(self):
        flow = AuthenticatedCampaignWorkflow(self.repo, FixtureExecution, LocalTestCommunication)
        brief = Brief('Provider Neutral', 'Product', 'Awareness', 'Creators', 'Clear',
                      ('#123456',), ('Instagram',), 3)
        return flow.create(self.owner, brief)

    def test_authenticated_workflow_persists_and_owner_scopes_campaign(self):
        campaign = self.create_campaign()
        reopened = CampaignRepository(self.path)
        self.assertEqual(reopened.get_campaign(self.owner, campaign['campaign_id'])['status'],
                         'pending_human_approval')
        self.assertIsNone(reopened.get_campaign(self.other, campaign['campaign_id']))
        with self.assertRaises(PermissionError):
            reopened.get_campaign('user-owner-a', campaign['campaign_id'])

    def test_approval_is_owner_scoped_single_use_and_audited(self):
        campaign = self.create_campaign()
        cid = campaign['campaign_id']
        self.assertIsNone(self.repo.decide_campaign(self.other, cid, True))
        decided = self.repo.decide_campaign(self.owner, cid, True)
        self.assertEqual(decided['status'], 'approved')
        history = CampaignRepository(self.path).approval_history(self.owner, cid)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]['actor_id'], self.owner.subject)
        self.assertEqual(history[0]['previous_status'], 'pending_human_approval')
        self.assertEqual(history[0]['new_status'], 'approved')
        with self.assertRaises(ValueError):
            self.repo.decide_campaign(self.owner, cid, False)
        with self.assertRaises(sqlite3.IntegrityError):
            with self.repo._db() as db:
                db.execute('UPDATE approval_history SET new_status=?', ('rejected',))
        self.assertEqual(len(self.repo.approval_history(self.owner, cid)), 1)

    def test_private_artifact_metadata_is_owner_scoped_and_bounded(self):
        campaign = self.create_campaign()
        cid = campaign['campaign_id']
        artifact_id = 'artifact-1'
        path = f'{self.owner.subject}/{cid}/{artifact_id}.svg'
        self.repo.record_artifact(self.owner, artifact_id=artifact_id, campaign_id=cid,
                                  storage_path=path, media_type='image/svg+xml',
                                  byte_length=100, sha256='a' * 64)
        self.assertEqual(self.repo.get_artifact(self.owner, artifact_id)['storage_path'], path)
        self.assertIsNone(self.repo.get_artifact(self.other, artifact_id))
        with self.assertRaises(PermissionError):
            self.repo.record_artifact(self.other, artifact_id='artifact-2', campaign_id=cid,
                                      storage_path=f'{self.other.subject}/{cid}/artifact-2.svg',
                                      media_type='image/svg+xml', byte_length=100, sha256='b' * 64)
        with self.assertRaises(ValueError):
            self.repo.record_artifact(self.owner, artifact_id='artifact-3', campaign_id=cid,
                                      storage_path=f'{self.owner.subject}/{cid}/artifact-3.svg',
                                      media_type='image/svg+xml', byte_length=10 * 1024 * 1024 + 1,
                                      sha256='c' * 64)

    def test_execution_authorization_budget_and_idempotency_survive_reopen(self):
        campaign = self.create_campaign()
        cid = campaign['campaign_id']
        args = dict(authorization_id='authorization-1', campaign_id=cid,
                    idempotency_key='idem-1', request_hash='a' * 64,
                    lyzr_limit=2, band_limit=8, expires_at=time.time() + 600)
        self.repo.authorize_execution(self.owner, **args)
        first = self.repo.begin_execution(self.owner, authorization_id='authorization-1',
                                          idempotency_key='idem-1', request_hash='a' * 64)
        self.assertTrue(first['created'])
        reopened = CampaignRepository(self.path)
        replay = reopened.begin_execution(self.owner, authorization_id='authorization-1',
                                          idempotency_key='idem-1', request_hash='a' * 64)
        self.assertEqual(replay['status'], 'pending')
        self.assertFalse(replay['created'], 'replayed request must not be dispatched again')
        with self.assertRaises(PermissionError):
            reopened.begin_execution(self.other, authorization_id='authorization-1',
                                     idempotency_key='idem-1', request_hash='a' * 64)
        with self.assertRaises(PermissionError):
            reopened.begin_execution(self.owner, authorization_id='authorization-1',
                                     idempotency_key='idem-1', request_hash='b' * 64)
        reopened.consume_budget(self.owner, 'authorization-1', lyzr=2, band=8)
        with self.assertRaises(ValueError):
            reopened.consume_budget(self.owner, 'authorization-1', lyzr=1)
        with self.assertRaises(sqlite3.IntegrityError):
            with reopened._db() as db:
                db.execute("UPDATE execution_requests SET request_hash=? WHERE authorization_id=?",
                           ('b' * 64, 'authorization-1'))
        reopened.finish_execution(self.owner, 'authorization-1', status='result_read_uncertain')
        with self.assertRaises(sqlite3.IntegrityError):
            with reopened._db() as db:
                db.execute("UPDATE execution_requests SET status='pending' WHERE authorization_id=?",
                           ('authorization-1',))

    def test_unresolved_live_attempt_blocks_a_new_idempotency_key(self):
        campaign = self.create_campaign()
        self.repo.prepare_live_attempt(self.owner, campaign_id='11111111-1111-4111-8111-111111111111',
            campaign_draft={'campaign_id': '11111111-1111-4111-8111-111111111111',
                            'generation_state': 'in_progress', 'status': 'pending_human_approval'},
            authorization_id='22222222-2222-4222-8222-222222222222',
            idempotency_key='33333333-3333-4333-8333-333333333333',
            request_hash='a' * 64, expires_at=time.time() + 600)
        with self.assertRaisesRegex(ValueError, 'requires reconciliation'):
            self.repo.prepare_live_attempt(self.owner, campaign_id='44444444-4444-4444-8444-444444444444',
                campaign_draft={'campaign_id': '44444444-4444-4444-8444-444444444444',
                                'generation_state': 'in_progress', 'status': 'pending_human_approval'},
                authorization_id='55555555-5555-4555-8555-555555555555',
                idempotency_key='66666666-6666-4666-8666-666666666666',
                request_hash='b' * 64, expires_at=time.time() + 600)

    def test_concurrent_live_attempts_allow_only_one_owner_attempt(self):
        barrier = threading.Barrier(2)
        repositories = [CampaignRepository(self.path), CampaignRepository(self.path)]

        def prepare(index):
            campaign_id, auth_id, idem = (str(uuid4()) for _ in range(3))
            barrier.wait(timeout=5)
            try:
                result = repositories[index].prepare_live_attempt(
                    self.owner, campaign_id=campaign_id,
                    campaign_draft={'campaign_id': campaign_id, 'generation_state': 'in_progress',
                                    'status': 'pending_human_approval'},
                    authorization_id=auth_id, idempotency_key=idem,
                    request_hash=str(index + 1) * 64, expires_at=time.time() + 600)
                return ('created', result['campaign']['campaign_id'])
            except ValueError as exc:
                return ('blocked', str(exc))

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(prepare, range(2)))
        self.assertEqual([kind for kind, _ in outcomes].count('created'), 1)
        self.assertEqual([kind for kind, _ in outcomes].count('blocked'), 1)
        self.assertIn('requires reconciliation', next(value for kind, value in outcomes if kind == 'blocked'))

    def test_budget_and_expiry_inputs_fail_closed(self):
        campaign = self.create_campaign()
        with self.assertRaises(ValueError):
            self.repo.authorize_execution(self.owner, authorization_id='bad', campaign_id=campaign['campaign_id'],
                idempotency_key='bad', request_hash='a' * 64, lyzr_limit=3, band_limit=8,
                expires_at=time.time() + 600)
        with self.assertRaises(ValueError):
            self.repo.authorize_execution(self.owner, authorization_id='expired', campaign_id=campaign['campaign_id'],
                idempotency_key='expired', request_hash='a' * 64, lyzr_limit=2, band_limit=8,
                expires_at=time.time() - 1)


if __name__ == '__main__':
    unittest.main()
