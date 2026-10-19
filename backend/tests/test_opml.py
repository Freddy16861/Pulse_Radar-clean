"""OPML import/export of the RSS list, with a sample trimmed from a real reader export (hn-popular-blogs-2025.opml)."""
from pathlib import Path
from xml.etree import ElementTree
from app import opml
from app.db import Session
from app.models import Source

SAMPLE = (Path(__file__).parent / 'fixtures' / 'hn_blogs.opml').read_text(encoding='utf-8')

def feeds():
    with Session() as s:
        return s.get(Source, 'rss_feeds').config_json['feeds']

def test_parse_reads_nested_outlines():
    found = opml.parse(SAMPLE)
    assert len(found) == 11 and found[0] == {'url': 'https://simonwillison.net/atom/everything/', 'name': 'simonwillison.net'}
    assert [f['url'] for f in found if f['url'].startswith('http://')] == ['http://antirez.com/rss', 'http://www.aaronsw.com/2002/feeds/pgessays.rss']

def test_import_appends_dedupes_and_lists_what_it_refused(client):
    before = feeds()
    assert len(before) == 7
    # One feed from the file is already subscribed (written slightly differently), plus local and private addresses.
    client.patch('/api/sources/rss_feeds', json={'feeds': before + [{'url': 'https://SimonWillison.net/atom/everything/', 'name': 'Simon'}]})
    text = SAMPLE.replace('</outline>\n  </body>', '<outline type="rss" text="lan" xmlUrl="https://192.168.1.20/feed"/>'
                          '<outline type="rss" text="router" xmlUrl="https://router.local/rss"/>'
                          '<outline type="rss" text="again" xmlUrl="https://www.jeffgeerling.com/blog.xml"/></outline>\n  </body>')
    preview = client.post('/api/sources/rss_feeds/opml', json={'opml': text, 'dry_run': True}).json()
    subscribed = feeds()
    assert preview['dry_run'] and preview['found'] == 14 and len(preview['added']) == 8 and len(subscribed) == 8  # nothing saved yet
    result = client.post('/api/sources/rss_feeds/opml', json={'opml': text}).json()
    assert [a['url'] for a in result['added']][:2] == ['https://www.jeffgeerling.com/blog.xml', 'https://www.seangoedecke.com/rss.xml']
    assert {d['url'] for d in result['duplicates']} == {'https://simonwillison.net/atom/everything/', 'https://www.jeffgeerling.com/blog.xml'}
    assert {(r['url'], r['reason']) for r in result['rejected']} == {
        ('http://antirez.com/rss', 'not_https'), ('http://www.aaronsw.com/2002/feeds/pgessays.rss', 'not_https'),
        ('https://192.168.1.20/feed', 'feed_url_not_public'), ('https://router.local/rss', 'feed_url_not_public')}
    saved = feeds()
    assert len(saved) == 16 == result['total'] and saved[:8] == subscribed  # appended, existing order kept
    assert next(f for f in saved if f['url'] == 'https://krebsonsecurity.com/feed/') == {'url': 'https://krebsonsecurity.com/feed/', 'name': 'krebsonsecurity.com', 'tier': 'T2'}
    # Importing the same file again adds nothing.
    assert client.post('/api/sources/rss_feeds/opml', json={'opml': text}).json()['added'] == []

def test_import_keeps_the_fifty_feed_limit():
    existing = [{'url': f'https://feed{i}.example.com/rss', 'name': ''} for i in range(48)]
    result = opml.plan(existing, opml.parse(SAMPLE))
    assert len(result['feeds']) == 50 and len(result['added']) == 2
    assert sum(r['reason'] == 'too_many_feeds' for r in result['rejected']) == 7

def test_import_refuses_what_is_not_an_opml_list(client):
    for text in ('<rss><channel/></rss>', 'not xml', '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]><opml><body/></opml>'):
        response = client.post('/api/sources/rss_feeds/opml', json={'opml': text})
        assert response.status_code == 400 and response.json()['error_code'] == 'invalid_opml', text
    assert client.post('/api/sources/youtube_channels/opml', json={'opml': SAMPLE}).json()['error_code'] == 'feeds_not_supported'

def test_export_round_trips_with_tiers(client):
    response = client.get('/api/sources/rss_feeds/opml')
    assert response.status_code == 200 and response.headers['content-type'].startswith('text/x-opml') and 'attachment' in response.headers['content-disposition']
    root = ElementTree.fromstring(response.text)
    outlines = root.findall('body/outline')
    assert len(outlines) == 7 and outlines[0].get('xmlUrl') == 'https://openai.com/news/rss.xml' and outlines[0].get('text') == 'OpenAI News'
    assert outlines[0].get('category') == '#T1' and root.findtext('head/title') == 'PulseRadar · RSS · AI 官方博客'
    assert [f['url'] for f in opml.parse(response.text)] == [f['url'] for f in feeds()]
