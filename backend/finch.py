"""Finch contract preparation; actual MCP connector must be supplied explicitly."""
import json
from .sponsor_http import ProviderError


class FinchSkill:
    """Maps internal skill names to owner-confirmed MCP tool names.

    No invented remote tool names, transport, or endpoint. Injected calls
    are offline fixtures unless a future separately approved connector is built.
    """
    mode = 'finch_contract_fixture'

    def __init__(self, tool_map, *, fixture_call, max_calls=1):
        if not 1 <= max_calls <= 3 or not isinstance(tool_map,dict) or not tool_map or not all(isinstance(k,str) and k.strip() and isinstance(v,str) and v.strip() for k,v in tool_map.items()):
            raise ValueError('Invalid Finch contract configuration')
        self.tools = dict(tool_map)
        self.call = fixture_call
        self.remaining = max_calls

    def invoke(self, skill, inputs):
        if skill not in self.tools or self.remaining <= 0:
            raise ProviderError('Finch skill not configured or fixture budget exhausted')
        if not isinstance(inputs,dict):
            raise ValueError('Skill inputs must be an object')
        self.remaining -= 1
        try:
            result = self.call(self.tools[skill],inputs)
            if not isinstance(result,dict) or len(json.dumps(result).encode()) > 65536:
                raise ValueError('Invalid fixture skill output')
            return result
        except Exception:
            raise ProviderError('Finch fixture invocation failed') from None
