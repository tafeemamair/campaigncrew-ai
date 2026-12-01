import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from backend.band import BandCommunication, ROOM, BandResponseError
from backend.band_continue import continue_exchange, verified_forward
from test_integrations import ENV, BandFixture


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,ENV,clear=True); self.env.start(); self.addCleanup(self.env.stop)
        self.original={'remote_id':str(uuid4()),'message_id':str(uuid4()),'campaign_id':str(uuid4()),'room_id':ROOM,'sender':'visual','recipient':'copy'}
        self.receipt={**self.original,'event':'retrieval_correlated','room_identity_source':'room_scoped_request','processing_status':'not_verified'}
        self.evidence=[{'event':'request_started','index':1,'method':'GET','role':'copy'},{'event':'request_returned','index':1},self.receipt]

    def test_verified_forward_rejects_mismatch(self):
        self.assertEqual(verified_forward(self.original,self.evidence),self.receipt)
        with self.assertRaises(BandResponseError): verified_forward(self.original,[*self.evidence[:2],{**self.receipt,'sender':'copy'}])

    def test_six_operations_no_original_submission(self):
        fixture=BandFixture(); events=[]
        band=BandCommunication(transport=fixture,polls=1,timeout=10,operation_budget=6,evidence=events.append)
        continue_exchange(band,self.receipt)
        self.assertEqual(len(fixture.calls),6)
        self.assertEqual([method for method,*_ in fixture.calls],['POST','POST','POST','GET','POST','POST'])
        self.assertTrue(fixture.calls[0][1].endswith(self.original['remote_id']+'/processing'))
        self.assertTrue(fixture.calls[1][1].endswith(self.original['remote_id']+'/processed'))
        self.assertEqual(len(fixture.rows),1)
        self.assertIn(self.original['remote_id'],fixture.rows[0]['content'])
        self.assertEqual(events[-1]['event'],'continuation_confirmed')

    def test_budget_rejects_before_network(self):
        fixture=BandFixture()
        band=BandCommunication(transport=fixture,polls=1,timeout=10,operation_budget=7)
        with self.assertRaises(BandResponseError): continue_exchange(band,self.receipt)
        self.assertFalse(fixture.calls)
