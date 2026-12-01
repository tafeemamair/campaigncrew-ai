"""Load only BAND credential fields from the ignored local configuration."""
import os
from pathlib import Path
from .sponsor_http import ProviderError

KEYS = ('BAND_VISUAL_API_KEY','BAND_COPY_API_KEY')


def load_band_credentials(path=Path('.env'), environ=None):
    target = os.environ if environ is None else environ
    values = {}
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            name, sep, raw = line.partition('=')
            name = name.strip()
            if sep and name in KEYS:
                if name in values:
                    raise ProviderError('Duplicate BAND configuration field')
                values[name] = raw.strip().strip('"').strip("'")
    result = {name:target.get(name) or values.get(name,'') for name in KEYS}
    if any(not value.startswith('band_a_') or any(c.isspace() for c in value) for value in result.values()):
        raise ProviderError('Missing or invalid BAND agent credential format')
    if len(set(result.values())) != 2:
        raise ProviderError('Distinct BAND agent credentials required')
    target.update(result)
    return {name:True for name in KEYS}
