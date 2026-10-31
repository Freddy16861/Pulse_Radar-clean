import { useEffect, useState } from 'react'
import { Copy, Rss } from 'lucide-react'
import { t, useLang } from './i18n'
import { catName } from './labels'

const feedName = (feed: { name: string; url: string }) => {
  const category = feed.url.match(/\/feed\/category\/([^/]+)\.xml$/)
  if (category) return t('rssout.category', { c: catName(decodeURIComponent(category[1])) })
  return feed.url.endsWith('/daily.xml') ? t('rssout.daily') : feed.url.endsWith('/selected.xml') ? t('rssout.selected') : feed.name
}

// RSS this machine serves (backend/app/outfeeds.py). Loopback only: a reader on this computer can subscribe, nothing else.
export function LocalFeeds() {
  useLang()
  const [feeds, setFeeds] = useState<{ name: string; url: string }[]>([])
  const [copied, setCopied] = useState('')
  useEffect(() => { fetch('/api/feeds').then(r => r.ok ? r.json() : []).then(setFeeds).catch(() => setFeeds([])) }, [])
  if (!feeds.length) return null
  return <>
    <h2 className="spaced">{t('rssout.title')}</h2>
    <p className="muted">{t('rssout.desc')}</p>
    <ul className="local-feeds">{feeds.map(feed => <li key={feed.url}>
      <Rss size={13}/><a href={feed.url} target="_blank" rel="noreferrer">{feedName(feed)}</a>
      <button className="icon-button" title={t('rssout.copy')} onClick={() => void navigator.clipboard?.writeText(feed.url).then(() => { setCopied(feed.url); setTimeout(() => setCopied(''), 1500) })}><Copy size={12}/>{copied === feed.url ? t('rssout.copied') : ''}</button>
    </li>)}</ul>
  </>
}
