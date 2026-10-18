import { useState } from 'react'
import { Save } from 'lucide-react'

type FeedConfig = { channels?: { id: string; name: string }[]; feeds?: { url: string; name: string }[] }
type Props = { platform: string; config: FeedConfig; busy: boolean; onSave: (patch: FeedConfig) => Promise<void> }

// One entry per line: "<channel id or URL> <name>" for YouTube, "<feed URL> <name>" for RSS.
const toText = (platform: string, config: FeedConfig) => platform === 'youtube'
  ? (config.channels || []).map(c => `${c.id} ${c.name}`.trim()).join('\n')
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
  const count = platform === 'youtube' ? config.channels?.length || 0 : config.feeds?.length || 0
  if (!open) return <button className="text-button feed-toggle" onClick={() => { setText(toText(platform, config)); setOpen(true) }}>{platform === 'youtube' ? `${count} 个频道` : `${count} 个订阅源`} · 编辑</button>
  return <div className="feed-editor">
    <label htmlFor={`feeds-${platform}`}>{platform === 'youtube' ? '每行一个频道：频道 ID 或 youtube.com/channel/ 链接，后面可写名称' : '每行一个订阅源：https 地址，后面可写名称'}</label>
    <textarea id={`feeds-${platform}`} value={text} rows={Math.min(10, Math.max(4, text.split('\n').length + 1))} onChange={e => { setText(e.target.value); setError('') }}/>
    {error && <p className="error-text">{error}</p>}
    <div className="actions"><button disabled={busy} onClick={() => {
      const patch = parse(platform, text)
      if (typeof patch === 'string') { setError(patch); return }
      void onSave(patch).then(() => setOpen(false)).catch(() => {})
    }}><Save size={14}/>保存</button><button onClick={() => setOpen(false)}>取消</button></div>
  </div>
}
