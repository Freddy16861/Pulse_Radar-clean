"""本机 RSS 输出 (outfeeds.py): loopback only, behind local_only like everything else; readers revalidate with the ETag."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from .db import Session

router = APIRouter()

# 本机 RSS 输出 (outfeeds.py): loopback only, behind local_only like everything else; readers revalidate with the ETag.
def feed_response(request: Request, xml: str):
    import hashlib
    etag = '"rss-' + hashlib.sha256(xml.encode()).hexdigest()[:24] + '"'
    headers = {'ETag': etag, 'Cache-Control': 'private, max-age=300, must-revalidate'}
    if etag in [tag.strip() for tag in request.headers.get('if-none-match', '').split(',')]:
        return Response(status_code=304, headers=headers)
    return Response(xml, media_type='application/rss+xml; charset=utf-8', headers=headers)

def feed_base(request: Request):
    return str(request.base_url).rstrip('/')

@router.api_route('/feed/daily.xml', methods=['GET', 'HEAD'])
def feed_daily(request: Request):
    from .outfeeds import daily_feed
    with Session() as s:
        return feed_response(request, daily_feed(s, feed_base(request)))

@router.api_route('/feed/selected.xml', methods=['GET', 'HEAD'])
def feed_selected(request: Request):
    from .outfeeds import selected_feed
    with Session() as s:
        return feed_response(request, selected_feed(s, feed_base(request)))

@router.api_route('/feed/category/{file}', methods=['GET', 'HEAD'])
def feed_category(request: Request, file: str):
    from .outfeeds import selected_feed, is_category
    name = file[:-4] if file.endswith('.xml') else ''
    if not is_category(name):
        raise HTTPException(404, 'feed_not_found')
    with Session() as s:
        return feed_response(request, selected_feed(s, feed_base(request), name))

@router.get('/api/feeds')
def feeds_index(request: Request):
    """The RSS feeds this machine serves, for the Settings page."""
    from .digest import CATEGORIES
    from .topic import OFF_TOPIC_CATEGORY
    from urllib.parse import quote
    base = feed_base(request)
    return [{'name': '日报与今日简报', 'url': base + '/feed/daily.xml'}, {'name': '高相关度线索', 'url': base + '/feed/selected.xml'}] + \
           [{'name': f'分类 · {c}', 'url': base + '/feed/category/' + quote(c) + '.xml'} for c in CATEGORIES if c != OFF_TOPIC_CATEGORY]
