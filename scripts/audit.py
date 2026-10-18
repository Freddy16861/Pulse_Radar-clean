"""Read-only capability probes; outputs only selected non-secret fields."""
import concurrent.futures
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    'hn_top': 'https://news.ycombinator.com/',
    'github_trending': 'https://github.com/trending?since=daily',
    'hf_trending': 'https://huggingface.co/models?sort=trending',
}

def read_page(url):
    run = subprocess.run(['curl.exe', '--fail', '--silent', '--show-error', '--max-time', '45', 'https://r.jina.ai/' + url], capture_output=True, timeout=50)
    if run.returncode:
        raise RuntimeError('reader_exit_' + str(run.returncode))
    return run.stdout.decode('utf-8')

def extract(source, text):
    if source == 'github_trending':
        matches = re.findall(r'^## \[([^\]]+)\]\((https://github\.com/[^/\s)]+/[^/\s)?]+)\)', text, re.M)
    elif source == 'hf_trending':
        matches = re.findall(r'#### ([\w.-]+/[\w.-]+)[^\]]*\]\((https://huggingface\.co/[^/\s)]+/[^/\s)?]+)\)', text)
    else:
        matches = re.findall(r'\d+\.\[\]\([^)]*vote\?[^)]*\)\[([^\]]+)\]\((https?://[^\s)]+)\)', text)
    return [{'title': title.strip(), 'url': url} for title, url in matches]

def probe_source(source, url):
    start = time.monotonic()
    try:
        text = read_page(url)
        items = extract(source, text)
        return {'source': source, 'url': url, 'status': 'success' if items else 'parse_failed', 'count': len(items), 'sample': items[:3], 'duration_ms': round((time.monotonic()-start)*1000)}
    except Exception as exc:
        return {'source': source, 'url': url, 'status': 'failed', 'error': str(exc)}

def probe_pi():
    entry = Path(os.environ['APPDATA']) / 'npm/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
    args = [shutil.which('node'), str(entry), '--mode', 'rpc', '--no-session', '--no-tools', '--no-extensions', '--no-mcp', '--no-skills', '--no-context-files', '--no-prompt-templates', '--offline']
    provider = Path.home() / '.pi/agent/npm/node_modules/pi-antigravity/src/index.ts'
    if provider.exists():
        # Load only the already installed provider; no discovery or extra tools.
        args += ['-e', str(provider)]
    proc = subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    events = []
    records = []
    # Consume stderr continuously without printing credentials or diagnostics.
    stderr = []
    threading.Thread(target=lambda: stderr.append(proc.stderr.read()), daemon=True).start()
    def reader():
        for line in iter(proc.stdout.readline, b''):
            try:
                record = json.loads(line)
                records.append(record)
                events.append(record.get('type'))
            except ValueError:
                events.append('invalid_json')
    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    def send(record):
        proc.stdin.write(json.dumps(record).encode() + b'\n')
        proc.stdin.flush()
    try:
        send({'id': 'audit-state', 'type': 'get_state'})
        until = time.monotonic() + 25
        while time.monotonic() < until and not records and proc.poll() is None:
            time.sleep(.1)
        state = next((r for r in records if r.get('id') == 'audit-state'), {})
        model = state.get('data', {}).get('model') or {}
        if not state.get('success'):
            return {'status': 'startup_failed', 'events': events, 'stderr_present': bool(stderr)}
        send({'id': 'audit-prompt', 'type': 'prompt', 'message': 'Reply with exactly this JSON and no other text: {"audit":"ok"}. Do not call any tools.'})
        until = time.monotonic() + 90
        while time.monotonic() < until and 'agent_settled' not in events and proc.poll() is None:
            time.sleep(.1)
        messages = [r.get('message', {}) for r in records if r.get('type') == 'message_end']
        answers = [''.join(c.get('text', '') for c in m.get('content', []) if c.get('type') == 'text') for m in messages if m.get('role') == 'assistant']
        good = any('"audit"' in a and '"ok"' in a for a in answers)
        import re
        errors = [r.get('error', '') for r in records if r.get('type') == 'response' and not r.get('success')]
        errors = [re.sub(r'(?:sk-|Bearer\s)[\w.\-]+', '[REDACTED]', e)[:400] for e in errors]
        return {'status': 'success' if good and 'agent_settled' in events else 'model_failed_or_timeout', 'provider': model.get('provider'), 'model': model.get('id'), 'events': list(dict.fromkeys(events)), 'result_valid': good, 'errors': errors, 'stop_reasons': [m.get('stopReason') for m in messages if m.get('role') == 'assistant']}
    finally:
        try:
            proc.stdin.close()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait()

if __name__ == '__main__':
    if '--pi' in sys.argv:
        print(json.dumps(probe_pi(), ensure_ascii=False))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            print(json.dumps(list(pool.map(lambda pair: probe_source(*pair), SOURCES.items())), ensure_ascii=False, indent=2))
