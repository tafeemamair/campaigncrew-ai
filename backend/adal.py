"""AdaL deliverable automation contract; no CLI or SDK invocation."""
import io
import zipfile
from .sponsor_http import ProviderError


class AdalAutomation:
    """Offline contract fixture for approved deliverable packaging."""
    mode = 'adal_contract_fixture'

    def __init__(self, *, fixture_package):
        self.fixture_package = fixture_package
        self.remaining = 1

    def package(self, campaign):
        if not isinstance(campaign,dict) or campaign.get('status') != 'approved':
            raise ProviderError('Human approval required before deliverable automation')
        if self.remaining <= 0:
            raise ProviderError('AdaL fixture budget exhausted')
        self.remaining -= 1
        try:
            data = self.fixture_package(campaign)
            if not isinstance(data,bytes) or not 0 < len(data) <= 10_000_000:
                raise ValueError('Invalid package')
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if not {'campaign.json','calendar.csv'}.issubset(archive.namelist()):
                    raise ValueError('Missing required deliverables')
            return data
        except Exception:
            raise ProviderError('AdaL fixture packaging failed') from None
