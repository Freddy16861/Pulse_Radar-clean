"""产出频率只显示: entries each source brought in over the last 7 days, shown in Settings; intervals are never changed."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from app.db import Session
from app.routes_sources import output_rates
from app.models import FetchRun, Source, Task
from app.sources import Batch, parse_board, parse_json
from app.tasks import ingest

FIXTURES = Path(__file__).parent / 'fixtures'

def scan(s, source, items, at):
    task = Task(task_type='scan')
    s.add(task); s.flush()
    run = FetchRun(source_id=source.id, task_id=task.id)
    s.add(run); s.flush()
    ingest(s, source, run, Batch(source.id, source.board, at.isoformat(), items, 'success', None, len(items), 'test', 1))

def test_counts_entries_first_seen_in_the_last_seven_days(client):
    now = datetime.now(timezone.utc)
    hn = parse_board('hn_top', (FIXTURES / 'hn.md').read_text(encoding='utf-8'))          # 2 real HN entries
    hf = parse_json('hf_trending', json.loads((FIXTURES / 'hf.json').read_text(encoding='utf-8')))  # 2 real HF models
    with Session.begin() as s:
        hn_source, hf_source = s.get(Source, 'hn_top'), s.get(Source, 'hf_trending')
        scan(s, hn_source, hn[:1], now - timedelta(days=10))   # first seen 10 days ago: outside the window
        scan(s, hn_source, hn, now - timedelta(days=2))        # seen again (not new) plus one new entry
        scan(s, hn_source, hn, now - timedelta(hours=1))       # nothing new
        scan(s, hf_source, hf, now - timedelta(hours=12))      # observed for half a day only
    with Session() as s:
        rates = output_rates(s, now)
    assert rates['hn_top'] == {'count': 1, 'per_day': 0.1, 'days': 7, 'observed_days': 7}
    # Observed for less than a day: averaged over one day, not stretched over seven.
    assert rates['hf_trending'] == {'count': 2, 'per_day': 2.0, 'days': 7, 'observed_days': 1.0}
    listed = {s['id']: s for s in client.get('/api/sources').json()}
    assert listed['hn_top']['output_7d']['count'] == 1 and listed['hn_top']['min_interval_minutes'] == 60
    assert listed['x_trends']['output_7d'] == {'count': 0, 'per_day': 0.0, 'days': 7, 'observed_days': 0}  # never scanned
    with Session() as s:
        assert s.get(Source, 'hn_top').min_interval_minutes == 60  # display only: the interval is not adjusted
