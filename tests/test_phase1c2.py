import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from backend.band_config import load_band_credentials
from backend.band import BandCommunication
from backend.band_smoke import smoke
from backend.sponsor_http import ProviderError
from backend.campaign_service import CampaignService
from backend.models import Brief, Message
from test_integrations import ENV, BandFixture


class Phase1C2Tests(unittest.TestCase):
    def test_secure_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'.env'
            path.write_text('BAND_VISUAL_API_KEY=band_a_fixture_v\nBAND_COPY_API_KEY="band_a_fixture_c"\nBAND_ROOM_ID=00000000-0000-4000-8000-000000000011\nBAND_VISUAL_AGENT_ID=00000000-0000-4000-8000-000000000012\nBAND_COPY_AGENT_ID=00000000-0000-4000-8000-000000000013\nUNRELATED=ignored\n')
            env = {}
            self.assertEqual(load_band_credentials(path,env),{'BAND_VISUAL_API_KEY':True,'BAND_COPY_API_KEY':True})
            self.assertNotIn('UNRELATED',env)
            self.assertEqual(env['BAND_ROOM_ID'],'00000000-0000-4000-8000-000000000011')
            self.assertEqual(env['BAND_VISUAL_AGENT_ID'],'00000000-0000-4000-8000-000000000012')
            path.write_text('BAND_VISUAL_API_KEY=band_a_fixture_v\nBAND_VISUAL_API_KEY=band_a_fixture_x\n')
            with self.assertRaises(ProviderError): load_band_credentials(path,{})

    def test_operation_cap_and_evidence(self):
        with patch.dict(os.environ,ENV,clear=True):
            fake = BandFixture(); events = []
            band = BandCommunication(transport=fake,operation_budget=10,evidence=events.append)
            self.assertTrue(smoke(band))
            self.assertEqual(len(fake.calls),10)
            self.assertEqual(band.remaining,0)
            self.assertEqual(sum(e['event']=='processed_confirmed' for e in events),2)
            self.assertNotIn(ENV['BAND_VISUAL_API_KEY'],json.dumps(events))
            with self.assertRaises(ProviderError): band.authenticate()

    def test_duplicate_submission(self):
        with patch.dict(os.environ,ENV,clear=True):
            fake = BandFixture(); band = BandCommunication(transport=fake)
            message = Message.create('campaign','visual','copy','concept',{})
            band.send(message); band.receive('campaign','copy'); band.complete()
            with self.assertRaises(ProviderError): band.send(message)
            self.assertEqual(len(fake.rows),1)

    def test_supervisor_timeout_and_marker(self):
        from backend import band_smoke
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'evidence.jsonl'
            with patch.object(band_smoke,'EVIDENCE',path), patch.object(band_smoke,'load_band_credentials'), patch.object(band_smoke.subprocess,'run',side_effect=subprocess.TimeoutExpired('fixture',60)) as run:
                self.assertEqual(band_smoke.supervised(),124)
                self.assertEqual(run.call_args.kwargs['timeout'],60)
                self.assertIn('deadline_exceeded',path.read_text())
                with self.assertRaises(FileExistsError): band_smoke.supervised()
                self.assertEqual(run.call_count,1)

    def test_approval_and_export(self):
        service = CampaignService()
        campaign = service.create(Brief('Brand','Product','Goal','Audience','Tone',('#abcdef',),('Instagram',),3))
        cid = campaign['campaign_id']
        with self.assertRaises(ValueError): service.export(cid)
        self.assertEqual(service.review(cid,True)['status'],'approved')
        with self.assertRaises(ValueError): service.review(cid,False)
        with zipfile.ZipFile(io.BytesIO(service.export(cid))) as archive:
            self.assertEqual(set(archive.namelist()),{'campaign.json','calendar.csv'})
            self.assertEqual(json.loads(archive.read('campaign.json'))['mode'],'local_fixture')
            self.assertEqual(len(archive.read('calendar.csv').splitlines()),4)

    def test_rejection_blocks_export(self):
        service = CampaignService()
        cid = service.create(Brief('Brand','Product','Goal','Audience','Tone',('#abcdef',),('Instagram',),1))['campaign_id']
        self.assertEqual(service.review(cid,False)['status'],'rejected')
        with self.assertRaises(ValueError): service.export(cid)

    def test_unknown_campaign_does_not_load_private_historical_evidence(self):
        service = CampaignService()
        with self.assertRaises(KeyError):
            service.get('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
