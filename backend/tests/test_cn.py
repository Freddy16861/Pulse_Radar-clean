import json
from pathlib import Path
from types import SimpleNamespace
import httpx
from app import social, sources
from app.sources import parse_json, fetch

FIXTURES = Path(__file__).parent / 'fixtures'

def load(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))

def text(name):
    return (FIXTURES / name).read_text(encoding='utf-8')

def source(source_id, platform, url=''):
    return SimpleNamespace(id=source_id, board='b', platform=platform, url=url, config_json={})

def test_public_chinese_boards_parse_real_shapes():
    douyin = parse_json('douyin_hot', load('douyin_hot.json'))
    assert len(douyin) == 3 and douyin[0].url.startswith('https://www.douyin.com/hot/') and douyin[0].metrics['hot_value'] > 0
    toutiao = parse_json('toutiao_hot', load('toutiao_hot.json'))
    assert len(toutiao) == 3 and toutiao[0].url.startswith('https://www.toutiao.com/trending/') and toutiao[0].metrics['heat'] > 0
    baidu = parse_json('baidu_hot', load('baidu_hot.json'))
    assert len(baidu) == 3 and [b.rank for b in baidu] == [1, 2, 3]  # the pinned row is dropped
    assert baidu[0].url.startswith('https://m.baidu.com/s?') and baidu[0].metrics == {}
    juejin = parse_json('juejin_hot', load('juejin_hot.json'))
    assert len(juejin) == 3 and juejin[0].url.startswith('https://juejin.cn/post/') and 'view' in juejin[0].metrics and juejin[0].byline
    words = parse_json('bilibili_hotword', load('bilibili_hotword.json'))
    assert len(words) == 3 and words[0].url.startswith('https://search.bilibili.com/all?keyword=') and words[0].metrics['heat'] > 0

def test_weibo_tables_skip_unranked_rows_and_keep_heat():
    tech = social.parse_weibo_hot([text('weibo_tech.html')])
    assert len(tech) == 4 and all(r['byline'].startswith('微博科技热搜') for r in tech)
    assert tech[0]['url'].startswith('https://s.weibo.com/weibo?q=') and 'Refer' not in tech[0]['url'] and tech[0]['metrics']['heat'] > 0
    hot = social.parse_weibo_hot([text('weibo_hot.html')])
    assert len(hot) == 3 and all(r['byline'].startswith('微博热搜') for r in hot)  # the pinned first row has no rank
    assert all('band_rank' not in r['url'] for r in hot) and all(not r['title'].startswith('#') for r in hot)

def test_bilibili_rank_reuses_video_shape():
    rows = social.parse_bilibili_rank([text('bilibili_rank.json')])
    assert len(rows) == 3 and rows[0]['url'].startswith('https://www.bilibili.com/video/BV') and rows[0]['metrics']['view'] > 0
    assert rows[0]['published_at'].endswith('+00:00') and ' · ' in rows[0]['byline']

async def test_chinese_sources_route_to_the_right_adapter(monkeypatch):
    seen = []
    real = httpx.AsyncClient
    def handler(request):
        seen.append((request.url.host, request.headers.get('referer')))
        return httpx.Response(200, json=load('douyin_hot.json'))
    monkeypatch.setattr(sources.httpx, 'AsyncClient', lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    batch = await fetch(source('douyin_hot', 'douyin', 'https://www.douyin.com/aweme/v1/web/hot/search/list/'))
    assert batch.status == 'success' and len(batch.items) == 3 and seen == [('www.douyin.com', 'https://www.douyin.com/')]
    opened = []
    async def fake_capture(urls, markers, login_marker=None, scrolls=4, html=False, **kw):
        opened.append((urls[0], html))
        return [text('weibo_tech.html')]
    monkeypatch.setattr(social, 'capture', fake_capture)
    weibo = await fetch(source('weibo_tech', 'weibo'))
    assert weibo.status == 'success' and len(weibo.items) == 4
    assert opened == [('https://s.weibo.com/top/summary?cate=tech', True)]

    wbi_calls = []
    def bili_handler(request):
        wbi_calls.append(request.url.path)
        if request.url.path == '/x/web-interface/nav':
            return httpx.Response(200, json={'code': 0, 'data': {'wbi_img': {
                'img_url': 'https://i0.hdslb.com/bfs/wbi/7cd084941338484aae1ad9425b84077c.png',
                'sub_url': 'https://i0.hdslb.com/bfs/wbi/4932caff0ff746eab6f01bf08b70ac45.png',
            }}})
        assert 'w_rid' in request.url.params and 'wts' in request.url.params
        return httpx.Response(200, json=load('bilibili_rank.json'))
    monkeypatch.setattr(sources.httpx, 'AsyncClient', lambda **kw: real(transport=httpx.MockTransport(bili_handler), **kw))
    bili = await fetch(source('bilibili_rank', 'bilibili'))
    assert bili.status == 'success' and len(bili.items) == 3
    assert wbi_calls == ['/x/web-interface/nav', '/x/web-interface/ranking/v2']
    assert bili.parser_version == 'bili-wbi-v1'
