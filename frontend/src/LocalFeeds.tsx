import { useEffect, useState } from 'react'
import { Copy, Rss } from 'lucide-react'

// RSS this machine serves (backend/app/outfeeds.py). Loopback only: a reader on this computer can subscribe, nothing else.
export function LocalFeeds() {
  const [feeds, setFeeds] = useState<{ name: string; url: string }[]>([])
  const [copied, setCopied] = useState('')
  useEffect(() => { fetch('/api/feeds').then(r => r.ok ? r.json() : []).then(setFeeds).catch(() => setFeeds([])) }, [])
  if (!feeds.length) return null
  return <>
    <h2 className="spaced">本机 RSS 输出</h2>
    <p className="muted">只在本机提供（127.0.0.1），用这台电脑上的 RSS 阅读器订阅；手机和其他设备无法访问。</p>
    <ul className="local-feeds">{feeds.map(feed => <li key={feed.url}>
      <Rss size={13}/><a href={feed.url} target="_blank" rel="noreferrer">{feed.name}</a>
      <button className="icon-button" title="复制订阅地址" onClick={() => void navigator.clipboard?.writeText(feed.url).then(() => { setCopied(feed.url); setTimeout(() => setCopied(''), 1500) })}><Copy size={12}/>{copied === feed.url ? '已复制' : ''}</button>
    </li>)}</ul>
  </>
}
