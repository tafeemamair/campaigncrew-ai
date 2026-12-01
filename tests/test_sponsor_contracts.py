import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from backend.lyzr import LyzrExecution
from backend.finch import FinchSkill
from backend.adal import AdalAutomation
from backend.sponsor_http import ProviderError


class SponsorContractTests(unittest.TestCase):
    def test_lyzr_local_config_no_network(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ',{},clear=True):
            path=Path(directory)/'.env'
            path.write_text('LYZR_API_KEY=fixture-key\nLYZR_USER_ID=user\nLYZR_VISUAL_AGENT_ID=visual\nLYZR_COPY_AGENT_ID=copy\n')
            adapter=LyzrExecution.from_local_config(path)
            self.assertFalse(adapter.http.allow_live)
            self.assertEqual(adapter.remaining,2)

    def test_finch_fixture_only_and_budget(self):
        calls=[]
        def fixture(name,inputs):
            calls.append(name); return {'assessment':'fixture'}
        adapter=FinchSkill({'brand_review':'owner-confirmed-example'},fixture_call=fixture)
        with self.assertRaises(ProviderError): adapter.invoke('unknown',{})
        self.assertEqual(adapter.invoke('brand_review',{}),{'assessment':'fixture'})
        with self.assertRaises(ProviderError): adapter.invoke('brand_review',{})
        self.assertEqual(calls,['owner-confirmed-example'])

    def test_adal_fixture_approval_gate(self):
        def package(campaign):
            out=io.BytesIO()
            with zipfile.ZipFile(out,'w') as archive:
                archive.writestr('campaign.json','{}'); archive.writestr('calendar.csv','day')
            return out.getvalue()
        adapter=AdalAutomation(fixture_package=package)
        with self.assertRaises(ProviderError): adapter.package({'status':'pending_human_approval'})
        self.assertTrue(adapter.package({'status':'approved'}))
        with self.assertRaises(ProviderError): adapter.package({'status':'approved'})
