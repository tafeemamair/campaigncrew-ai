"""Independent Finch Remote MCP OAuth client for CampaignCrew.

Uses the official MCP Python SDK. The client requests only the runtime's
documented scope allowlist and stores its OAuth state in Windows Credential
Manager. OAuth callbacks must be handled by the integrating host; this module
never imports or reads Codex's OAuth store.
"""
from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import queue
import threading
import webbrowser
from typing import Protocol, Any

from .finch_runtime import ENDPOINT, REQUIRED_SCOPES, OPTIONAL_SCOPES, ALLOWED_SCOPES
from .sponsor_http import ProviderError

CLIENT_NAME = 'CampaignCrew AI Finch Runtime'
REDIRECT_URI = 'http://127.0.0.1:8765/callback'
KEYRING_SERVICE = 'CampaignCrew AI Finch Runtime MCP OAuth'
_TOKEN_KEY = 'oauth-token'
_CLIENT_KEY = 'oauth-client-info'


class Keyring(Protocol):
    def get_password(self, service_name: str, username: str) -> str | None: ...
    def set_password(self, service_name: str, username: str, password: str) -> None: ...
    def delete_password(self, service_name: str, username: str) -> None: ...


class WindowsKeyringTokenStorage:
    """MCP TokenStorage backed by the OS credential vault, separate from Codex."""
    def __init__(self, keyring_backend: Keyring):
        self.keyring = keyring_backend

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        raw = self.keyring.get_password(KEYRING_SERVICE, _TOKEN_KEY)
        return OAuthToken.model_validate_json(raw) if raw else None

    async def set_tokens(self, tokens):
        self.keyring.set_password(KEYRING_SERVICE, _TOKEN_KEY, tokens.model_dump_json())

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        raw = self.keyring.get_password(KEYRING_SERVICE, _CLIENT_KEY)
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def set_client_info(self, client_info):
        self.keyring.set_password(KEYRING_SERVICE, _CLIENT_KEY, client_info.model_dump_json())

    async def clear(self):
        for name in (_TOKEN_KEY, _CLIENT_KEY):
            try:
                self.keyring.delete_password(KEYRING_SERVICE, name)
            except Exception:
                pass


class LocalOAuthCallback:
    """One-use loopback callback. Authorization data stays in process memory."""
    def __init__(self, timeout_seconds=300, requested_scopes=None):
        self.timeout_seconds = timeout_seconds
        self.requested_scopes = frozenset(requested_scopes or REQUIRED_SCOPES)
        self.result = queue.Queue(maxsize=1)
        self.server = None
        self.thread = None

    def start(self):
        result_queue = self.result
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                from urllib.parse import parse_qs, urlparse
                parsed = urlparse(self.path)
                if parsed.path != '/callback' or self.client_address[0] not in {'127.0.0.1', '::1'}:
                    self.send_error(404)
                    return
                params = parse_qs(parsed.query)
                values = {key: params.get(key, [None])[0] for key in ('code', 'state', 'iss', 'error')}
                try:
                    result_queue.put_nowait(values)
                except queue.Full:
                    pass
                body = b'Finch sign-in response received. You may close this tab.'
                self.send_response(200)
                self.send_header('Content-Type', 'text/plain; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                return
        try:
            self.server = HTTPServer(('127.0.0.1', 8765), Handler)
        except OSError as exc:
            raise ProviderError('Finch OAuth callback port is unavailable') from exc
        self.thread = threading.Thread(target=self.server.serve_forever, name='finch-oauth-callback', daemon=True)
        self.thread.start()

    async def redirect_handler(self, authorization_url):
        if not self.server:
            raise ProviderError('Finch OAuth callback is not ready')
        from urllib.parse import parse_qs, urlparse
        scope_value = parse_qs(urlparse(authorization_url).query).get('scope', [''])[0]
        actual_scopes = frozenset(scope_value.split())
        if (not REQUIRED_SCOPES.issubset(actual_scopes)
                or not actual_scopes.issubset(ALLOWED_SCOPES)
                or actual_scopes != self.requested_scopes):
            raise ProviderError('Finch OAuth scope challenge differs from the approved runtime scope set')
        if not webbrowser.open(authorization_url, new=1, autoraise=True):
            raise ProviderError('Could not open Finch authorization in the browser')

    async def callback_handler(self):
        from mcp.client.auth import AuthorizationCodeResult
        try:
            params = await asyncio.to_thread(self.result.get, True, self.timeout_seconds)
        except queue.Empty as exc:
            raise ProviderError('Finch OAuth approval timed out') from exc
        if params.get('error') or not params.get('code') or not params.get('state'):
            raise ProviderError('Finch OAuth approval was not completed')
        return AuthorizationCodeResult(code=params['code'], state=params['state'], iss=params.get('iss'))

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def create_oauth_provider(storage, redirect_handler, callback_handler, *, include_skill_discovery=False):
    """Build an isolated human OAuth client with the requested narrow scopes.

    The Finch consent screen and subsequent identity read remain authoritative.
    Rejects if the server grants any scope beyond REQUIRED_SCOPES plus the
    optional Skill discovery scope.
    """
    try:
        from pydantic import AnyUrl
        from mcp.client.auth import OAuthClientProvider
        from mcp.shared.auth import OAuthClientMetadata
    except ImportError as exc:
        raise ProviderError('Install the optional Finch runtime dependencies') from exc
    scopes = REQUIRED_SCOPES | (OPTIONAL_SCOPES if include_skill_discovery else frozenset())
    metadata = OAuthClientMetadata(
        client_name=CLIENT_NAME,
        redirect_uris=[AnyUrl(REDIRECT_URI)],
        grant_types=['authorization_code', 'refresh_token'],
        response_types=['code'],
        scope=' '.join(sorted(scopes)),
    )
    return OAuthClientProvider(
        server_url=ENDPOINT,
        client_metadata=metadata,
        storage=storage,
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
    )


class McpSdkFinchSession:
    """Synchronous adapter for CampaignCrew's dedicated SDK-backed OAuth client.

    Each mounted operation opens a fresh SDK session. OAuth refresh/registration
    state is held in the dedicated OS keyring storage object supplied here.
    """
    endpoint = ENDPOINT

    def __init__(self, oauth_provider, *, timeout_seconds=10):
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 10:
            raise ValueError('Finch MCP operation timeout must be 1–10 seconds')
        self.auth = oauth_provider
        self.timeout_seconds = timeout_seconds
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name='finch-mcp-runtime', daemon=True)
        self._thread.start()

    def _run(self, coro):
        try:
            future = asyncio.run_coroutine_threadsafe(coro, self._loop)
            return future.result(timeout=600)
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError('Finch MCP operation failed or timed out') from None

    async def _call(self, tool_name, arguments=None, *, discover=False):
        try:
            import httpx2
            from mcp import Client
            from mcp.client.streamable_http import streamable_http_client
        except ImportError as exc:
            raise ProviderError('Install the optional Finch runtime dependencies') from exc
        async with httpx2.AsyncClient(
            auth=self.auth,
            timeout=httpx2.Timeout(self.timeout_seconds, read=self.timeout_seconds),
            follow_redirects=False,
        ) as http_client:
            transport = streamable_http_client(ENDPOINT, http_client=http_client)
            async with Client(transport) as session:
                if discover:
                    tools = await session.list_tools()
                    return {
                        tool.name: {'inputSchema': getattr(tool, 'input_schema', getattr(tool, 'inputSchema', None))}
                        for tool in tools.tools
                    }
                result = await session.call_tool(tool_name, arguments or {})
                if getattr(result, 'is_error', getattr(result, 'isError', False)):
                    raise ProviderError('Finch MCP tool returned an error')
                structured = getattr(result, 'structured_content', getattr(result, 'structuredContent', None))
                if isinstance(structured, dict):
                    return {'structuredContent': structured}
                for block in getattr(result, 'content', []):
                    text = getattr(block, 'text', None)
                    if isinstance(text, str):
                        try:
                            parsed = json.loads(text)
                        except ValueError:
                            continue
                        if isinstance(parsed, dict):
                            return {'structuredContent': parsed}
                raise ProviderError('Finch MCP tool returned no structured result')

    def discover_tools(self) -> dict[str, dict[str, Any]]:
        return self._run(self._call('', discover=True))

    def call_mounted(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(name, str) or name not in {
            'identity_actor_get', 'agent_market_catalog_detail',
            'agent_market_buyer_call_eligibility_get',
            'agent_market_buyer_direct_invocation_create',
            'agent_market_buyer_invocation_get',
        }:
            raise ProviderError('Finch tool is outside the CampaignCrew runtime allowlist')
        return self._run(self._call(name, arguments))

    def close(self):
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
        if not self._loop.is_closed():
            self._loop.close()


def build_keyring_storage():
    """Select an OS-backed keyring and fail closed on plaintext fallback stores."""
    try:
        import keyring
    except ImportError as exc:
        raise ProviderError('Install the optional Finch runtime dependencies') from exc
    try:
        backend = keyring.get_keyring()
        if getattr(backend, 'priority', 0) <= 0:
            raise RuntimeError('No secure OS credential vault available')
    except Exception as exc:
        raise ProviderError('No secure OS credential vault available') from exc
    return WindowsKeyringTokenStorage(backend)


def build_independent_finch_session(*, include_skill_discovery=False):
    """Create a separate SDK OAuth client and loopback browser callback.

    Start before the first MCP call so the authorization redirect can complete.
    The caller must close both the session and callback server during shutdown.
    """
    storage = build_keyring_storage()
    scopes = REQUIRED_SCOPES | (OPTIONAL_SCOPES if include_skill_discovery else frozenset())
    callback = LocalOAuthCallback(requested_scopes=scopes)
    callback.start()
    try:
        provider = create_oauth_provider(
            storage, callback.redirect_handler, callback.callback_handler,
            include_skill_discovery=include_skill_discovery,
        )
        return McpSdkFinchSession(provider), storage, callback
    except Exception:
        callback.close()
        raise
