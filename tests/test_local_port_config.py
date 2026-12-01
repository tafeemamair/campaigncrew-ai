"""Focused checks for the shared local FastAPI port configuration."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LocalPortConfigurationTests(unittest.TestCase):
    def test_backend_launcher_defaults_to_8001_and_checks_availability_before_start(self):
        source = (ROOT / 'scripts' / 'start-backend.ps1').read_text(encoding='utf-8')
        self.assertIn('[int]$Port = 8001', source)
        self.assertIn('TcpListener', source)
        self.assertLess(source.index('$portProbe.Start()'), source.index('uvicorn backend.api:app'))
        self.assertIn('--port $Port', source)
        self.assertNotIn('Stop-Process', source)

    def test_backend_launcher_requires_live_generation_flags_to_remain_off(self):
        source = (ROOT / 'scripts' / 'start-backend.ps1').read_text(encoding='utf-8')
        self.assertIn("$env:CAMPAIGN_LIVE_ENABLED -ne '0'", source)
        self.assertIn("$env:CAMPAIGN_LIVE_GATES_ACCEPTED -ne '0'", source)
        self.assertIn("'SUPABASE_SERVICE_ROLE_KEY'", source)

    def test_frontend_rewrite_and_setup_use_the_same_loopback_port(self):
        next_config = (ROOT / 'frontend' / 'next.config.mjs').read_text(encoding='utf-8')
        setup = (ROOT / 'frontend' / 'README.md').read_text(encoding='utf-8')
        self.assertIn("'http://127.0.0.1:8001'", next_config)
        self.assertIn('CAMPAIGN_API_ORIGIN=http://127.0.0.1:8001', setup)


if __name__ == '__main__':
    unittest.main()
