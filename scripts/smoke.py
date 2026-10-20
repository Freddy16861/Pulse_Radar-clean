"""Real local API smoke; network source requests run in the actual backend."""
import json
import time
import urllib.request

BASE = 'http://127.0.0.1:8765/api'
def request(path, data=None):
    req = urllib.request.Request(BASE+path, data=json.dumps(data).encode() if data is not None else None, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)

def scan():
    job = request('/scans', {})
    # A full scan reads 25 sources (Reddit alone ~1 min, browser sources 20–60 s each): about 4 minutes.
    until = time.monotonic()+600
    while time.monotonic() < until:
        task = request('/scans/'+job['task_id'])
        if task['status'] in ('succeeded','partial','failed','interrupted','cancelled'):
            return task
        time.sleep(.5)
    raise TimeoutError('scan_not_finished')

if __name__ == '__main__':
    first = scan()
    count1 = request('/events?limit=100')['total']
    second = scan()
    count2 = request('/events?limit=100')['total']
    print(json.dumps({'first': first, 'second': second, 'events_first': count1, 'events_second': count2}, ensure_ascii=False, indent=2))
    assert first['status'] == 'succeeded', 'not_all_sources_succeeded'
    assert second['status'] == 'succeeded', 'repeat_scan_failed'
    assert count1 == count2, 'repeat_scan_created_events'
    assert len(first['sources']) == 3 and all(row['count'] > 0 for row in first['sources'])
