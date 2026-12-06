"""本机 RSS 输出, from an edition, a brief and events trimmed from the real database (2026-10-19)."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree
from sqlalchemy import select
from app.db import Session
from app.models import Brief, DailyReport, Event, EventCluster, EventSignal, Feedback, FetchRun, Signal, Snapshot, Source, Story, Task

DATA = json.loads((Path(__file__).parent / 'fixtures' / 'outfeeds.json').read_text(encoding='utf-8'))

def shift(stamp, delta):
    return (datetime.fromisoformat(stamp) + delta).isoformat() if stamp else None

def load():
    """The real rows, moved in time so the newest is an hour old (the 7-day window keeps working as the calendar moves)."""
    newest = max(datetime.fromisoformat(e['first_seen_at']) for e in DATA['events'])
    delta = datetime.now(timezone.utc) - timedelta(hours=1) - newest
    with Session.begin() as s:
        boards = {}
        # The fixture rows came from the original boards; the topic radar's account and paper sources sort before them.
        for source in s.scalars(select(Source).where(Source.id.not_in(['x_accounts', 'hf_papers'])).order_by(Source.id)):
            boards.setdefault(source.platform, source)
        task = Task(task_type='scan'); s.add(task); s.flush()
        runs = {}
        for e in DATA['events']:
            s.add(Event(id=e['id'], canonical_url=e['canonical_url'], title=e['title'], first_seen_at=shift(e['first_seen_at'], delta), insight_json=e['insight_json']))
        s.flush()
        for sig in DATA['signals']:
            signal = Signal(platform=sig['platform'], external_id=sig['external_id'], canonical_url=sig['canonical_url'], title=sig['title'],
                            published_at=shift(sig['published_at'], delta), first_seen_at=shift(sig['first_seen_at'], delta), byline=sig['byline'], tier=sig['tier'])
            s.add(signal); s.flush()
            s.add(EventSignal(event_id=sig['event_id'], signal_id=signal.id))
            source = boards[sig['platform']]
            if source.id not in runs:
                runs[source.id] = FetchRun(source_id=source.id, task_id=task.id); s.add(runs[source.id]); s.flush()
            s.add(Snapshot(source_id=source.id, signal_id=signal.id, fetch_run_id=runs[source.id].id, observed_at=signal.first_seen_at, rank=1, metrics_json={}))
        daily = DATA['daily']
        s.add(DailyReport(**{**daily, 'created_at': shift(daily['created_at'], delta)}))
        brief_task = Task(task_type='brief', status='succeeded'); s.add(brief_task); s.flush()
        s.add(Brief(id=DATA['brief']['id'], task_id=brief_task.id, created_at=shift(DATA['brief']['created_at'], delta), model_name=DATA['brief']['model_name'], content_json=DATA['brief']['content_json']))
    return delta

def parse(response):
    root = ElementTree.fromstring(response.content)
    return root, root.findall('channel/item')

def by_title(prefix):
    return next(e for e in DATA['events'] if e['title'].startswith(prefix))

def test_daily_feed_has_one_item_per_edition_and_brief(client):
    load()
    response = client.get('/feed/daily.xml')
    assert response.status_code == 200 and response.headers['content-type'] == 'application/rss+xml; charset=utf-8'
    root, items = parse(response)
    assert root.findtext('channel/title') == 'PulseRadar · 日报与今日简报' and root.find('channel/{http://www.w3.org/2005/Atom}link').get('href') == 'http://127.0.0.1:8765/feed/daily.xml'
    guids = [i.findtext('guid') for i in items]
    assert guids == [f"daily-{DATA['daily']['edition_date']}", f"brief-{DATA['brief']['id']}"]  # newest first: the edition came after the brief
    edition, brief = items
    lead = DATA['daily']['content_json']['items'][0]
    assert edition.findtext('title') == f"规则日报 · {DATA['daily']['edition_date']} — {lead['title']}" and edition.findtext('category') == '规则日报'
    body = edition.findtext('description')
    assert f'href="{lead["url"]}"' in body and '<h3>快讯</h3>' in body and lead['what'] in body
    topic = DATA['brief']['content_json']['topics'][0]
    assert brief.findtext('title').endswith(DATA['brief']['content_json']['headline']) and topic['title'] in brief.findtext('description')
    cited = next(e for e in DATA['events'] if e['id'] == topic['event_ids'][0])
    assert f'href="{cited["canonical_url"]}"' in brief.findtext('description')
    assert edition.findtext('pubDate').endswith('GMT') and edition.find('guid').get('isPermaLink') == 'false'

def test_selected_feed_keeps_leads_over_their_tier_bar_one_per_story(client):
    load()
    _, items = parse(client.get('/feed/selected.xml'))
    titles = {i.findtext('link'): i for i in items}
    # Kept: T1 at 94/95, a T2 open-source lead at 85, the HOT DeepSeek trend at 95. Dropped: hot-list chatter at 5–20 and a HOT lead at 75 (< 76).
    assert by_title('Gemini 4 Argon: Built')['canonical_url'] in titles and by_title('DeepSeek-V4.1-Flash-1017')['canonical_url'] in titles
    assert by_title('How Third Moment')['canonical_url'] in titles and by_title('DeepSeek-V4.1-Flash Delivers')['canonical_url'] in titles
    assert by_title('Deepseek')['canonical_url'] not in titles
    assert all((e['insight_json'] or {}).get('relevance', 0) >= 60 for e in DATA['events'] if e['canonical_url'] in titles)
    gemini = titles[by_title('Gemini 4 Argon: Built')['canonical_url']]
    insight = by_title('Gemini 4 Argon: Built')['insight_json']
    assert gemini.findtext('title') == insight['title_zh'] and gemini.findtext('category') == insight['category']
    assert insight['what'] in gemini.findtext('description') and '相关度 100 · 官方一手' in gemini.findtext('description')
    # Two reports of one story fold into one item, spoken for by the higher score.
    with Session.begin() as s:
        story = Story(); s.add(story); s.flush()
        for prefix in ('Gemini 4 Argon: Built', 'Gemini 4 Argon taught'):
            s.add(EventCluster(event_id=by_title(prefix)['id'], status='done', story_id=story.id, role='root'))
    _, folded = parse(client.get('/feed/selected.xml'))
    assert len(folded) == len(items) - 1
    # Ignored leads leave the feed.
    with Session.begin() as s:
        s.add(Feedback(event_id=by_title('How Third Moment')['id'], action='ignored'))
    assert by_title('How Third Moment')['canonical_url'] not in {i.findtext('link') for i in parse(client.get('/feed/selected.xml'))[1]}

def test_category_feeds_and_etag_revalidation(client):
    load()
    response = client.get('/feed/category/' + quote('AI 模型') + '.xml')
    root, items = parse(response)
    assert root.findtext('channel/title') == 'PulseRadar · AI 模型' and items and all(i.findtext('category') == 'AI 模型' for i in items)
    assert client.get('/feed/category/' + quote('不存在') + '.xml').status_code == 404
    assert client.get('/feed/category/AI.json').status_code == 404
    etag = response.headers['etag']
    again = client.get('/feed/category/' + quote('AI 模型') + '.xml', headers={'If-None-Match': etag})
    assert again.status_code == 304 and again.content == b'' and again.headers['etag'] == etag
    assert client.get('/feed/selected.xml', headers={'If-None-Match': etag}).status_code == 200  # another document, another tag
    # Same content, same tag: nothing time-dependent goes into the document.
    assert client.get('/feed/category/' + quote('AI 模型') + '.xml').headers['etag'] == etag
    assert client.head('/feed/daily.xml').status_code == 200
    index = client.get('/api/feeds').json()
    assert index[0]['url'] == 'http://127.0.0.1:8765/feed/daily.xml' and len(index) == 9  # 2 feeds + 7 categories: 大众热点 is never served
    assert not any('大众热点' in i['name'] for i in index)
    assert client.get('/feed/category/' + quote('大众热点') + '.xml').status_code == 404

def test_feeds_stay_local(client):
    assert client.get('/feed/daily.xml', headers={'host': 'pulseradar.example'}).status_code == 403
    assert client.get('/feed/selected.xml', headers={'origin': 'https://reader.example'}).status_code == 403
    assert client.get('/feed/daily.xml', headers={'host': '127.0.0.1:8765'}).status_code == 200
    assert 'access-control-allow-origin' not in client.get('/feed/daily.xml').headers

def test_old_leads_leave_the_selected_feed(client):
    load()
    with Session.begin() as s:
        event = s.get(Event, by_title('Gemini 4 Argon: Built')['id'])
        event.first_seen_at = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    assert by_title('Gemini 4 Argon: Built')['canonical_url'] not in {i.findtext('link') for i in parse(client.get('/feed/selected.xml'))[1]}
