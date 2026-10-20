"""OPML import and export of the RSS feed list (the format feed readers exchange subscriptions in).

Import appends: feeds already on the list are skipped, every address passes the same public-address
check as a feed typed into Settings, and anything refused is listed with its reason instead of being
saved. The list keeps its 50-feed limit; feeds past it are listed as too_many_feeds.
"""
import re
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.etree import ElementTree
# Feeds and OPML files come from the network or the user: parse without DTDs or entity expansion.
from defusedxml import ElementTree as SafeElementTree
from xml.sax.saxutils import escape, quoteattr
from .sources import canonical_url, public_url
from .tiers import feed_tier

MAX_FEEDS = 50

def canonical(url: str) -> str:
    try:
        return canonical_url(url)
    except ValueError:
        return url

def parse(text: str) -> list[dict]:
    """Feeds in an OPML document: every outline with an xmlUrl, nested folders included. Raises ValueError('invalid_opml')."""
    # No DTDs or entities: a subscription list never needs them, and they are how XML bombs work.
    if re.search(r'<!\s*(DOCTYPE|ENTITY)', text, re.I):
        raise ValueError('invalid_opml')
    try:
        root = SafeElementTree.fromstring(text.lstrip('﻿'))
    except ElementTree.ParseError:
        raise ValueError('invalid_opml')
    if root.tag.lower() != 'opml':
        raise ValueError('invalid_opml')
    feeds = []
    for outline in root.iter('outline'):
        url = (outline.get('xmlUrl') or outline.get('xmlurl') or '').strip()
        if url:
            feeds.append({'url': url, 'name': (outline.get('title') or outline.get('text') or '').strip()[:100]})
    return feeds

def plan(existing: list[dict], incoming: list[dict]) -> dict:
    """What an import would do: {'feeds': the new full list, 'added', 'duplicates', 'rejected': [{url, reason}]}."""
    seen = {feed['url'] for feed in existing} | {canonical(feed['url']) for feed in existing}
    feeds, added, duplicates, rejected = list(existing), [], [], []
    for entry in incoming:
        if not entry['url'].lower().startswith('https://'):
            rejected.append({'url': entry['url'], 'name': entry['name'], 'reason': 'not_https'})
            continue
        try:
            url = public_url(entry['url'])
        except ValueError as exc:
            rejected.append({'url': entry['url'], 'name': entry['name'], 'reason': str(exc)})
            continue
        if url in seen:
            duplicates.append({'url': url, 'name': entry['name']})
            continue
        if len(feeds) >= MAX_FEEDS:
            rejected.append({'url': url, 'name': entry['name'], 'reason': 'too_many_feeds'})
            continue
        seen.add(url)
        feed = {'url': url, 'name': entry['name'], 'tier': feed_tier({'url': url}, 'T2')}
        feeds.append(feed)
        added.append(feed)
    return {'feeds': feeds, 'added': added, 'duplicates': duplicates, 'rejected': rejected}

def export(feeds: list[dict], title: str) -> str:
    """OPML 2.0 with one rss outline per feed; the tier rides along as a category (#T1 / #T1_5 / #T2)."""
    outlines = '\n'.join(
        f'    <outline type="rss" text={quoteattr(f.get("name") or f["url"])} title={quoteattr(f.get("name") or f["url"])} xmlUrl={quoteattr(f["url"])}'
        + (f' category={quoteattr("#" + f["tier"])}' if f.get('tier') else '') + '/>'
        for f in feeds)
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<opml version="2.0">\n  <head>\n    <title>{escape(title)}</title>\n'
            f'    <dateCreated>{format_datetime(datetime.now(timezone.utc))}</dateCreated>\n  </head>\n  <body>\n{outlines}\n  </body>\n</opml>\n')
