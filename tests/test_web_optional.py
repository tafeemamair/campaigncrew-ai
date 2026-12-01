"""Runtime verification only when optional dependencies are installed."""
import importlib.util
import io
import tempfile
import unittest
from backend.demo import demo


class OptionalWebTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('PIL'), 'Pillow not installed')
    def test_render_png(self):
        from PIL import Image
        from backend.rendering import PillowRenderer
        campaign = demo()
        image = Image.open(io.BytesIO(PillowRenderer().render(campaign['visual_concept'],campaign['copy'])))
        self.assertEqual(image.format,'PNG')
        self.assertEqual(image.size,(1080,1080))
        image.verify()

    @unittest.skipUnless(importlib.util.find_spec('fastapi') and importlib.util.find_spec('httpx'), 'FastAPI/httpx not installed')
    def test_api_review_export(self):
        from fastapi.testclient import TestClient
        from backend.api import create_app
        with tempfile.TemporaryDirectory() as directory:
            client = TestClient(create_app(database_path=f'{directory}/campaigns.sqlite3'))
            self.addCleanup(client.close)
            self.assertEqual(client.get('/health').json()['mode'],'local_fixture')
            self.assertEqual(client.get('/api/campaigns').status_code,401)
            request = {'brand':'Brand','product':'Product','objective':'Goal','audience':'Audience','tone':'Tone','colors':['#123456'],'platforms':['Instagram'],'duration':3}
            response = client.post('/api/demo/campaigns',json=request)
            self.assertEqual(response.status_code,201)
            self.assertEqual(response.json()['mode'],'local_fixture')
