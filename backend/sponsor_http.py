"""Explicit opt-in HTTPS transport; no automatic write retries or redirects."""
import json
import os
import urllib.request
import urllib.error


class ProviderError(RuntimeError): pass


def required(name):
    value = os.environ.get(name, '').strip()
    if not value:
        raise ProviderError(f'Missing configuration: {name}')
    return value


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class HTTPS:
    def __init__(self, *, allow_live=False):
        self.allow_live = allow_live

    def request(self, method, url, key, body=None, timeout=10):
        if not self.allow_live:
            raise ProviderError('Live operations disabled')
        try:
            request = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers={'X-API-Key':key,'Content-Type':'application/json'}, method=method)
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
                raw = response.read(1_048_577)
                if len(raw) > 1_048_576:
                    raise ProviderError('Response too large')
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            raise ProviderError(f'Provider HTTP {exc.code}') from None
        except (OSError, ValueError):
            raise ProviderError('Provider transport or response failure') from None
