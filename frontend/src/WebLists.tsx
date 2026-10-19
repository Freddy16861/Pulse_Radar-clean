import { useState } from 'react'
import { Pencil, Plus, Save, Search, Trash2 } from 'lucide-react'
import { PreviewResult, type Preview } from './FeedPreview'

// 网页列表: sites without RSS, read from their list page with CSS selectors (backend/app/sources.py parse_web_list).
export type WebList = {
  url: string; name: string; tier?: string; itemSelector: string; linkSelector?: string; titleSelector?: string
  publishedAtSelector?: string; summarySelector?: string; allowUrlPrefixes?: string[]; denyUrlPrefixes?: string[]
}
type Props = { lists: WebList[]; busy: boolean; onSave: (lists: WebList[]) => Promise<void>; onPreview: (entry: WebList) => Promise<Preview> }

const blank: WebList = { url: 'https://', name: '', itemSelector: '', publishedAtSelector: 'time' }
const SELECTORS: [keyof WebList, string, string][] = [
  ['itemSelector', '条目选择器（必填）', '选中每一条新闻，而不是包住所有新闻的容器，如 .news-list > .news-item'],
  ['linkSelector', '链接选择器', '条目内的链接；不填取条目本身或其中第一个链接'],
  ['titleSelector', '标题选择器', '不填用链接文字'],
  ['publishedAtSelector', '日期选择器', '依次读 datetime、content、title 属性和文字；没有日期的条目扫描不收'],
  ['summarySelector', '摘要选择器', '可不填，扫描时会补读原文开头'],
]
const lines = (text: string) => text.split('\n').map(l => l.trim()).filter(Boolean)

function Editor({ initial, busy, onCancel, onDone, onPreview }: { initial: WebList; busy: boolean; onCancel: () => void; onDone: (entry: WebList) => void; onPreview: Props['onPreview'] }) {
  const [entry, setEntry] = useState<WebList>(initial)
  const [allow, setAllow] = useState((initial.allowUrlPrefixes || []).join('\n'))
  const [deny, setDeny] = useState((initial.denyUrlPrefixes || []).join('\n'))
  const [preview, setPreview] = useState<Preview | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const current = (): WebList => ({ ...entry, url: entry.url.trim(), allowUrlPrefixes: lines(allow), denyUrlPrefixes: lines(deny) })
  const valid = entry.url.trim().startsWith('https://') && entry.itemSelector.trim() !== ''
  const field = (key: keyof WebList) => ({ value: (entry[key] as string) || '', onChange: (e: React.ChangeEvent<HTMLInputElement>) => { setEntry({ ...entry, [key]: e.target.value }); setPreview(null) } })
  return <div className="web-list-editor">
    <div className="field-grid">
      <label>列表页地址<input {...field('url')} placeholder="https://example.com/news"/></label>
      <label>名称<input {...field('name')} placeholder="如 Anthropic News"/></label>
      <label>等级<select value={entry.tier || ''} onChange={e => setEntry({ ...entry, tier: e.target.value || undefined })}>
        <option value="">自动（官方域名为官方一手，否则媒体与个人）</option><option value="T1">官方一手</option><option value="T1_5">准官方</option><option value="T2">媒体与个人</option>
      </select></label>
      {SELECTORS.map(([key, label, hint]) => <label key={key} title={hint}>{label}<input {...field(key)} placeholder={hint}/></label>)}
      <label>只收这些地址开头（每行一个）<textarea rows={2} value={allow} onChange={e => { setAllow(e.target.value); setPreview(null) }} placeholder="https://example.com/news/"/></label>
      <label>排除这些地址开头（每行一个）<textarea rows={2} value={deny} onChange={e => { setDeny(e.target.value); setPreview(null) }}/></label>
    </div>
    <p className="muted small">只读网页原始 HTML，不执行 JavaScript；浏览器里能看到、源代码里没有的内容抓不到。先试抓，确认抓到的是文章而不是导航、日期与原文一致再保存。</p>
    {error && <p className="error-text">{error}</p>}
    {preview && <PreviewResult preview={preview}/>}
    <div className="actions">
      <button disabled={!valid || loading} onClick={() => { setLoading(true); setError(''); setPreview(null); onPreview(current()).then(setPreview).catch(e => setError((e as Error).message)).finally(() => setLoading(false)) }}><Search size={14}/>{loading ? '试抓中…' : '试抓'}</button>
      <button className="primary" disabled={!valid || busy} onClick={() => onDone(current())}><Save size={14}/>保存</button>
      <button onClick={onCancel}>取消</button>
    </div>
  </div>
}

export function WebLists({ lists, busy, onSave, onPreview }: Props) {
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<number | null>(null)  // index, or lists.length for a new one
  if (!open) return <button className="text-button feed-toggle" onClick={() => setOpen(true)}>{lists.length} 个网页列表 · 编辑</button>
  const save = (next: WebList[]) => void onSave(next).then(() => setEditing(null)).catch(() => {})
  return <div className="feed-editor">
    <label>没有 RSS 的网站：用 CSS 选择器从列表页读标题、链接和日期，只收近 7 天有日期的条目</label>
    <ul className="web-list-rows">{lists.map((entry, i) => editing === i
      ? <li key={entry.url}><Editor initial={entry} busy={busy} onPreview={onPreview} onCancel={() => setEditing(null)} onDone={e => save(lists.map((x, j) => j === i ? e : x))}/></li>
      : <li key={entry.url}><span><strong>{entry.name || entry.url}</strong><small>{entry.url}</small></span>
        <button className="icon-button" title="编辑" disabled={editing !== null} onClick={() => setEditing(i)}><Pencil size={14}/></button>
        <button className="icon-button" title="删除" disabled={busy || editing !== null} onClick={() => { if (confirm(`删除网页列表「${entry.name || entry.url}」？已采集的条目会保留。`)) save(lists.filter((_, j) => j !== i)) }}><Trash2 size={14}/></button>
      </li>)}</ul>
    {editing === lists.length
      ? <Editor initial={blank} busy={busy} onPreview={onPreview} onCancel={() => setEditing(null)} onDone={e => save([...lists, e])}/>
      : <div className="actions"><button disabled={editing !== null} onClick={() => setEditing(lists.length)}><Plus size={14}/>新增网页列表</button><button onClick={() => { setEditing(null); setOpen(false) }}>收起</button></div>}
  </div>
}
