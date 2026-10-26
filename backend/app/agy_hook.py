"""PreToolUse hook for agy: every tool call PulseRadar did not authorize is denied.

agy loads its whole toolset (shell, files, browser, web search…) and has no switch to turn it off, so
this hook is the boundary. Mode 'closed' denies every call; mode 'research' allows only the
pulseradar_read MCP tool on an allowlisted HTTPS URL. agy blocks the call when a hook fails (checked:
a crashing hook stops the tool), and any doubt here answers deny.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agy_tools import allowed  # noqa: E402

# agy namespaces a plugin's MCP server as <plugin>_<server>.
SERVER = 'pulseradar_pulseradar'

def decide(mode, payload):
    call = (payload or {}).get('toolCall') or {}
    if mode == 'research' and call.get('name') == 'call_mcp_tool':
        args = call.get('args') or {}
        arguments = args.get('Arguments') or {}
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {}
        url = arguments.get('url') if isinstance(arguments, dict) else None
        if args.get('ServerName') == SERVER and args.get('ToolName') == 'pulseradar_read' and isinstance(url, str) and allowed(url):
            return {'decision': 'allow', 'reason': 'pulseradar_read on an allowlisted host',
                    # Headless agy cannot ask, so the grant for this one call travels with the decision.
                    'permissionOverrides': [f'mcp({SERVER}/pulseradar_read)']}
        return {'decision': 'deny', 'reason': 'Only pulseradar_read on allowlisted hosts is authorized.'}
    return {'decision': 'deny', 'reason': 'PulseRadar: tools are disabled for this task.' if mode != 'research' else 'Only pulseradar_read is authorized.'}

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'closed'
    try:
        payload = json.loads(sys.stdin.buffer.read().decode('utf-8'))
    except ValueError:
        payload = {}
    sys.stdout.write(json.dumps(decide(mode, payload)))

if __name__ == '__main__':
    main()
