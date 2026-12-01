"""Load only BAND credential fields from the ignored local configuration."""
import os
from pathlib import Path
from uuid import UUID
from .sponsor_http import ProviderError

KEYS = ('BAND_VISUAL_API_KEY','BAND_COPY_API_KEY')
IDENTITY_DEFAULTS = {
    'BAND_ROOM_ID': '00000000-0000-4000-8000-000000000001',
    'BAND_VISUAL_AGENT_ID': '00000000-0000-4000-8000-000000000002',
    'BAND_COPY_AGENT_ID': '00000000-0000-4000-8000-000000000003',
}


def load_band_credentials(path=Path('.env'), environ=None):
    target = os.environ if environ is None else environ
    values = {}
    allowed = set(KEYS) | set(IDENTITY_DEFAULTS)
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            name, sep, raw = line.partition('=')
            name = name.strip()
            if sep and name in allowed:
                if name in values:
                    raise ProviderError('Duplicate BAND configuration field')
                values[name] = raw.strip().strip('"').strip("'")
    result = {name:target.get(name) or values.get(name,'') for name in KEYS}
    if any(not value.startswith('band_a_') or any(c.isspace() for c in value) for value in result.values()):
        raise ProviderError('Missing or invalid BAND agent credential format')
    if len(set(result.values())) != 2:
        raise ProviderError('Distinct BAND agent credentials required')
    target.update(result)
    identity = {name:target.get(name) or values.get(name) or default
                for name, default in IDENTITY_DEFAULTS.items()}
    try:
        identity = {name: str(UUID(value)) for name, value in identity.items()}
    except (ValueError, TypeError, AttributeError):
        raise ProviderError('Invalid BAND identity configuration') from None
    if identity['BAND_VISUAL_AGENT_ID'] == identity['BAND_COPY_AGENT_ID']:
        raise ProviderError('Distinct BAND agent identifiers required')
    target.update(identity)
    return {name:True for name in KEYS}
