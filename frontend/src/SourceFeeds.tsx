import { useState } from 'react'
import { Save, Search } from 'lucide-react'
import { PreviewResult, type Preview } from './FeedPreview'

type Tiered = { tier?: string }
type FeedConfig = { channels?: ({ id: string; name: string } & Tiered)[]; feeds?: ({ url: string; name: string } & Tiered)[]; subreddits?: { name: string }[]; accounts?: ({ name: string } & Tiered)[] }
type Props = { platform: string; config: FeedConfig; busy: boolean; onSave: (patch: FeedConfig) => Promise<void>; onPreview?: (url: string) => Promise<Preview> }

// An optional "#T1" / "#T1_5" / "#T2" on a line sets that feed's or account's tier (backend/app/tiers.py).
const TIER = /\s#(T1_5|T1|T2)\b/i
const tierTag = (e: Tiered) => e.tier ? ` #${e.tier}` : ''
function splitTier(line: string): [string, string | undefined] {
  const m = line.match(TIER)
  return m ? [line.replace(TIER, '').trim(), m[1].toUpperCase()] : [line, undefined]
}

// One entry per line: "<channel id or URL> <name>" for YouTube, "<feed URL> <name>" for RSS, a subreddit name for Reddit.
const toText = (platform: string, config: FeedConfig) => platform === 'youtube'
  ? (config.channels || []).map(c => `${c.id} ${c.name}`.trim() + tierTag(c)).join('\n')
  : platform === 'reddit'
    ? (config.subreddits || []).map(r => r.name).join('\n')
    : platform === 'instagram_accounts'
      ? (config.accounts || []).map(a => a.name + tierTag(a)).join('\n')
      : (config.feeds || []).map(f => `${f.url} ${f.name}`.trim() + tierTag(f)).join('\n')

function parse(platform: string, text: string): FeedConfig | string {
  const lines = text.split('\n').map(l => l.trim()).filter(Boolean)
  if (platform === 'youtube') {
    const channels = []
    for (const raw of lines) {
      const [line, tier] = splitTier(raw)
      const id = line.match(/UC[\w-]{22}/)?.[0]
      if (!id) return `无法识别频道 ID：${line}（需要 UC 开头的 24 位 ID 或 /channel/ 链接）`
      channels.push({ id, name: line.replace(/\S*UC[\w-]{22}\S*/, '').trim(), tier })
    }
    return { channels }
  }
  if (platform === 'reddit') {
    const subreddits = []
    for (const line of lines) {
      const name = line.replace(/^(https?:\/\/(www\.)?reddit\.com)?\/?(r\/)?/i, '').replace(/\/.*$/, '')
      if (!/^[A-Za-z0-9_]{2,21}$/.test(name)) return `无法识别子版：${line}（写子版名，如 LocalLLaMA 或 r/LocalLLaMA）`
      subreddits.push({ name })
    }
    if (subreddits.length > 10) return '最多 10 个子版'
    return { subreddits }
  }
  if (platform === 'instagram_accounts') {
    const accounts = []
    for (const raw of lines) {
      const [line, tier] = splitTier(raw)
      const name = line.replace(/^(https?:\/\/(www\.)?instagram\.com)?\/?@?/i, '').replace(/\/.*$/, '')
      if (!/^[A-Za-z0-9._]{1,30}$/.test(name)) return `无法识别账号：${line}（写账号名，如 openai 或 instagram.com/openai）`
      accounts.push({ name: name.toLowerCase(), tier })
    }
    if (accounts.length > 10) return '最多 10 个账号'
    return { accounts }
  }
  const feeds = []
  for (const raw of lines) {
    const [line, tier] = splitTier(raw)
    const [url, ...name] = line.split(/\s+/)
    if (!url.startsWith('https://')) return `订阅源需要 https 地址：${line}`
    feeds.push({ url, name: name.join(' '), tier })
  }
  return { feeds }
}

// Try a feed before adding it: fetch once, show what a scan would get, then append it to the list.
function TryFeed({ onPreview, onAdd }: { onPreview: (url: string) => Promise<Preview>; onAdd: (line: string) => void }) {
  const [url, setUrl] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const run = () => { setLoading(true); setError(''); setPreview(null); onPreview(url.trim()).then(setPreview).catch(e => setError((e as Error).message)).finally(() => setLoading(false)) }
  return <div className="feed-preview">
    <div className="preview-bar">
      <input aria-label="试抓订阅地址" value={url} placeholder="https://… 先试抓一个订阅地址，确认抓到的是文章再加入" onChange={e => { setUrl(e.target.value); setPreview(null); setError('') }} onKeyDown={e => { if (e.key === 'Enter' && url.trim().startsWith('https://')) run() }}/>
      <button disabled={loading || !url.trim().startsWith('https://')} onClick={run}><Search size={14}/>{loading ? '试抓中…' : '试抓'}</button>
    </div>
    {error && <p className="error-text">{error}</p>}
    {preview && <>
      <PreviewResult preview={preview}/>
      <button onClick={() => { onAdd(`${url.trim()} ${preview.title || ''}`.trim()); setUrl(''); setPreview(null) }}>加入列表（保存后生效）</button>
    </>}
  </div>
}

export function SourceFeeds({ platform, config, busy, onSave, onPreview }: Props) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState(() => toText(platform, config))
  const [error, setError] = useState('')
  const count = platform === 'youtube' ? config.channels?.length || 0 : platform === 'reddit' ? config.subreddits?.length || 0 : platform === 'instagram_accounts' ? config.accounts?.length || 0 : config.feeds?.length || 0
  const unit = platform === 'youtube' ? '个频道' : platform === 'reddit' ? '个子版' : platform === 'instagram_accounts' ? '个账号' : '个订阅源'
  if (!open) return <button className="text-button feed-toggle" onClick={() => { setText(toText(platform, config)); setOpen(true) }}>{count} {unit} · 编辑</button>
  return <div className="feed-editor">
    <label htmlFor={`feeds-${platform}`}>{platform === 'youtube' ? '每行一个频道：频道 ID 或 youtube.com/channel/ 链接，后面可写名称' : platform === 'reddit' ? '每行一个子版名，最多 10 个；popular 为全站热门，单独读取，其余合并成一个订阅' : platform === 'instagram_accounts' ? '每行一个 Instagram 账号名，最多 10 个；每个账号扫描约 11 秒，只收近 7 天的帖子' : '每行一个订阅源：https 地址，后面可写名称'}{platform !== 'reddit' && '。行末可写 #T1（官方一手）、#T1_5（准官方）或 #T2（媒体与个人）'}</label>
    <textarea id={`feeds-${platform}`} value={text} rows={Math.min(10, Math.max(4, text.split('\n').length + 1))} onChange={e => { setText(e.target.value); setError('') }}/>
    {error && <p className="error-text">{error}</p>}
    {platform === 'rss' && onPreview && <TryFeed onPreview={onPreview} onAdd={line => setText(t => (t.trim() ? t.trimEnd() + '\n' : '') + line)}/>}
    <div className="actions"><button disabled={busy} onClick={() => {
      const patch = parse(platform, text)
      if (typeof patch === 'string') { setError(patch); return }
      void onSave(patch).then(() => setOpen(false)).catch(() => {})
    }}><Save size={14}/>保存</button><button onClick={() => setOpen(false)}>取消</button></div>
  </div>
}
