"""Run the read-only CampaignCrew Finch OAuth identity/schema preflight."""
import json
import os
from pathlib import Path

from .finch_mcp_client import build_independent_finch_session
from .finch_runtime import FinchNativeRuntime, SQLiteInvocationStore
from .sponsor_http import ProviderError


def prepare():
    expected_account = os.environ.get('FINCH_EXPECTED_ACCOUNT_ID', '').strip()
    if not expected_account:
        raise ProviderError('Missing configuration: FINCH_EXPECTED_ACCOUNT_ID')
    session = callback = None
    try:
        session, storage, callback = build_independent_finch_session(include_skill_discovery=False)
        runtime = FinchNativeRuntime(
            session, expected_account,
            SQLiteInvocationStore(Path('artifacts') / 'finch-runtime.sqlite3'),
            allow_identity_read=True, allow_invocation=False,
        )
        discovered = runtime.discover()
        identity = runtime.verify_identity()
        contract = runtime.verify_agent_contract()
        result = {
            'campaigncrew_mcp_connected': True,
            'identity_verified': identity['account_matches'],
            'auth_rail': identity['auth_rail'],
            'environment': identity['environment'],
            'required_scopes_present': identity['required_scopes_present'],
            'skill_discovery_requested': False,
            'verified_agent_version': contract and 'd9da08e9-9c77-4fff-b106-507fd78cc272',
            'mounted_tool_count': len(discovered),
            'invocation_authorized': False,
            'runtime_live_verified': False,
        }
        print(json.dumps(result, sort_keys=True))
        return 0
    except Exception as exc:
        # Avoid printing OAuth callbacks, server content, or authorization data.
        print(json.dumps({'campaigncrew_mcp_connected': False,
                          'error_type': type(exc).__name__}, sort_keys=True))
        return 1
    finally:
        if session:
            session.close()
        if callback:
            callback.close()


if __name__ == '__main__':
    raise SystemExit(prepare())
