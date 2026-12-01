import json
import tempfile
import unittest
from pathlib import Path
from backend.sponsor_readiness import readiness


class SponsorReadinessTests(unittest.TestCase):
    def test_presence_without_secret_disclosure(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'.env'
            path.write_text('LYZR_API_KEY=private-example\nLYZR_USER_ID=user-example\nLYZR_VISUAL_AGENT_ID=visual-example\nLYZR_COPY_AGENT_ID=copy-example\n')
            result=readiness(path,{})
            self.assertTrue(result['lyzr']['configured'])
            self.assertFalse(result['lyzr']['live_verified'])
            self.assertNotIn('private-example',json.dumps(result))
