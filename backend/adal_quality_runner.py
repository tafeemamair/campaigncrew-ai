"""Isolated AdaL SDK process entry point. It receives only a review prompt on stdin."""
from __future__ import annotations

import asyncio
import importlib.metadata
import json
import os
from pathlib import Path
import sys

from .adal_quality import MODEL, SDK_VERSION, decode_event_content


TOOL_GROUPS = ['Bash', 'Edit', 'Read', 'Search', 'Web', 'Image', 'Video', 'Consult']


def _category(exc: BaseException) -> str:
    name = type(exc).__name__.casefold()
    summary = str(exc).casefold()
    if any(term in name or term in summary for term in ('auth', 'unauthor', 'credential', 'sign in', 'login')):
        return 'authentication'
    if any(term in name for term in ('connection', 'runtime', 'protocol')):
        return 'runtime_unavailable'
    return 'provider_failed'


async def _run(prompt: str) -> dict:
    if importlib.metadata.version('adal-agent-sdk') != SDK_VERSION:
        return {'ok': False, 'category': 'runtime_unavailable'}
    runtime_path = os.environ.get('ADAL_RUNTIME_PATH', '')
    if not runtime_path or not Path(runtime_path).is_absolute() or not Path(runtime_path).is_file():
        return {'ok': False, 'category': 'runtime_unavailable'}
    from adal_agent_sdk import AdalAgentClient, AdalAgentOptions, PermissionResult

    async def deny_all_tools(_name, _input, _context):
        return PermissionResult.deny('Tools are disabled for this review.')

    options = AdalAgentOptions(
        workspace=str(Path.cwd()),
        model=MODEL,
        runtime_path=runtime_path,
        permission_mode='default',
        disabled_default_tools=TOOL_GROUPS,
        can_use_tool=deny_all_tools,
    )
    events = []
    invocations = 0
    try:
        async with AdalAgentClient(options) as client:
            invocations += 1
            await client.query(prompt)
            async for event in client.receive_events(timeout=360):
                if isinstance(event, dict):
                    events.append(event)
                if event.get('type') in ('command.completed', 'command.failed'):
                    break
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
            raise
        return {'ok': False, 'category': _category(exc), 'query_invocations': invocations,
                'tool_invocations': 0}
    response, tool_invoked, failure = decode_event_content(events)
    if tool_invoked:
        return {'ok': False, 'category': 'tool_invocation', 'query_invocations': invocations,
                'tool_invocations': 1}
    if failure:
        return {'ok': False, 'category': failure, 'query_invocations': invocations,
                'tool_invocations': 0}
    return {'ok': True, 'query_invocations': invocations, 'tool_invocations': 0,
            'response': response}


def main() -> int:
    try:
        request = json.load(sys.stdin)
        prompt = request.get('prompt') if isinstance(request, dict) else None
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 32_000:
            result = {'ok': False, 'category': 'malformed_response'}
        else:
            result = asyncio.run(_run(prompt))
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        result = {'ok': False, 'category': _category(exc)}
    sys.stdout.write(json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    sys.stdout.flush()
    return 0 if result.get('ok') is True else 2


if __name__ == '__main__':
    raise SystemExit(main())
