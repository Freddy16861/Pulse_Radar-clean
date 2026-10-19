import { useState } from 'react'
import { Save } from 'lucide-react'

type FeedConfig = { channels?: { id: string; name: string }[]; feeds?: { url: string; name: string }[]; subreddits?: { name: string }[]; accounts?: { name: string }[] }
type Props = { platform: string; config: FeedConfig; busy: boolean; onSave: (patch: FeedConfig) => Promise<void> }

// One entry per line: "<channel id or URL> <name>" for YouTube, "<feed URL> <name>" for RSS, a subreddit name for Reddit.
const toText = (platform: string, config: FeedConfig) => platform === 'youtube'
  ? (config.channels || []).map(c => `${c.id} ${c.name}`.trim()).join('\n')
  : platform === 'reddit'
    ? (config.subreddits || []).map(r => r.name).join('\n')
    : platform === 'instagram_accounts'
      ? (config.accounts || []).map(a => a.name).join('\n')
      : (config.feeds || []).map(f => `${f.url} ${f.name}`.trim()).join('\n')

function parse(platform: string, text: string): FeedConfig | string {
  const lines = text.split('\n').map(l => l.trim()).filter(Boolean)
  if (platform === 'youtube') {
    const channels = []
    for (const line of lines) {
      const id = line.match(/UC[\w-]{22}/)?.[0]
      if (!id) return `无法识别频道 ID：${line}（需要 UC 开头的 24 位 ID 或 /channel/ 链接）`
      channels.push({ id, name: line.replace(/\S*UC[\w-]{22}\S*/, '').trim() })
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
    for (const line of lines) {
      const name = line.replace(/^(https?:\/\/(www\.)?instagram\.com)?\/?@?/i, '').replace(/\/.*$/, '')
      if (!/^[A-Za-z0-9._]{1,30}$/.test(name)) return `无法识别账号：${line}（写账号名，如 openai 或 instagram.com/openai）`
      accounts.push({ name: name.toLowerCase() })
    }
    if (accounts.length > 10) return '最多 10 个账号'
    return { accounts }
  }
  const feeds = []
  for (const line of lines) {
    const [url, ...name] = line.split(/\s+/)
    if (!url.startsWith('https://')) return `订阅源需要 https 地址：${line}`
    feeds.push({ url, name: name.join(' ') })
  }
  return { feeds }
}

export function SourceFeeds({ platform, config, busy, onSave }: Props) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState(() => toText(platform, config))
  const [error, setError] = useState('')
  const count = platform === 'youtube' ? config.channels?.length || 0 : platform === 'reddit' ? config.subreddits?.length || 0 : platform === 'instagram_accounts' ? config.accounts?.length || 0 : config.feeds?.length || 0
  const unit = platform === 'youtube' ? '个频道' : platform === 'reddit' ? '个子版' : platform === 'instagram_accounts' ? '个账号' : '个订阅源'
  if (!open) return <button className="text-button feed-toggle" onClick={() => { setText(toText(platform, config)); setOpen(true) }}>{count} {unit} · 编辑</button>
  return <div className="feed-editor">
    <label htmlFor={`feeds-${platform}`}>{platform === 'youtube' ? '每行一个频道：频道 ID 或 youtube.com/channel/ 链接，后面可写名称' : platform === 'reddit' ? '每行一个子版名，最多 10 个；popular 为全站热门，单独读取，其余合并成一个订阅' : platform === 'instagram_accounts' ? '每行一个 Instagram 账号名，最多 10 个；每个账号扫描约 11 秒，只收近 7 天的帖子' : '每行一个订阅源：https 地址，后面可写名称'}</label>
    <textarea id={`feeds-${platform}`} value={text} rows={Math.min(10, Math.max(4, text.split('\n').length + 1))} onChange={e => { setText(e.target.value); setError('') }}/>
    {error && <p className="error-text">{error}</p>}
    <div className="actions"><button disabled={busy} onClick={() => {
      const patch = parse(platform, text)
      if (typeof patch === 'string') { setError(patch); return }
      void onSave(patch).then(() => setOpen(false)).catch(() => {})
    }}><Save size={14}/>保存</button><button onClick={() => setOpen(false)}>取消</button></div>
  </div>
}
