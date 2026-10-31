import { useState } from 'react'
import { Pencil, Plus, Save, Search, Trash2 } from 'lucide-react'
import { PreviewResult, type Preview } from './FeedPreview'
import { t, useLang } from './i18n'
import { TIER_IDS, tierName } from './labels'

// 网页列表: sites without RSS, read from their list page with CSS selectors (backend/app/sources.py parse_web_list).
export type WebList = {
  url: string; name: string; tier?: string; itemSelector: string; linkSelector?: string; titleSelector?: string
  publishedAtSelector?: string; summarySelector?: string; allowUrlPrefixes?: string[]; denyUrlPrefixes?: string[]
}
type Props = { lists: WebList[]; busy: boolean; onSave: (lists: WebList[]) => Promise<void>; onPreview: (entry: WebList) => Promise<Preview> }

const blank: WebList = { url: 'https://', name: '', itemSelector: '', publishedAtSelector: 'time' }
const SELECTORS: (keyof WebList)[] = ['itemSelector', 'linkSelector', 'titleSelector', 'publishedAtSelector', 'summarySelector']
const lines = (text: string) => text.split('\n').map(l => l.trim()).filter(Boolean)

function Editor({ initial, busy, onCancel, onDone, onPreview }: { initial: WebList; busy: boolean; onCancel: () => void; onDone: (entry: WebList) => void; onPreview: Props['onPreview'] }) {
  useLang()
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
      <label>{t('web.url')}<input {...field('url')} placeholder="https://example.com/news"/></label>
      <label>{t('web.name')}<input {...field('name')} placeholder={t('web.namePh')}/></label>
      <label>{t('web.tier')}<select value={entry.tier || ''} onChange={e => setEntry({ ...entry, tier: e.target.value || undefined })}>
        <option value="">{t('web.tierAuto')}</option>{TIER_IDS.filter(id => id !== 'HOT').map(id => <option key={id} value={id}>{tierName(id)}</option>)}
      </select></label>
      {SELECTORS.map(key => <label key={key} title={t(`web.sel.${key}.hint`)}>{t(`web.sel.${key}`)}<input {...field(key)} placeholder={t(`web.sel.${key}.hint`)}/></label>)}
      <label>{t('web.allow')}<textarea rows={2} value={allow} onChange={e => { setAllow(e.target.value); setPreview(null) }} placeholder="https://example.com/news/"/></label>
      <label>{t('web.deny')}<textarea rows={2} value={deny} onChange={e => { setDeny(e.target.value); setPreview(null) }}/></label>
    </div>
    <p className="muted small">{t('web.note')}</p>
    {error && <p className="error-text">{error}</p>}
    {preview && <PreviewResult preview={preview}/>}
    <div className="actions">
      <button disabled={!valid || loading} onClick={() => { setLoading(true); setError(''); setPreview(null); onPreview(current()).then(setPreview).catch(e => setError((e as Error).message)).finally(() => setLoading(false)) }}><Search size={14}/>{loading ? t('feed.trying') : t('feed.try')}</button>
      <button className="primary" disabled={!valid || busy} onClick={() => onDone(current())}><Save size={14}/>{t('common.save')}</button>
      <button onClick={onCancel}>{t('common.cancel')}</button>
    </div>
  </div>
}

export function WebLists({ lists, busy, onSave, onPreview }: Props) {
  useLang()
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<number | null>(null)  // index, or lists.length for a new one
  if (!open) return <button className="text-button feed-toggle" onClick={() => setOpen(true)}>{t('web.toggle', { n: lists.length })}</button>
  const save = (next: WebList[]) => void onSave(next).then(() => setEditing(null)).catch(() => {})
  return <div className="feed-editor">
    <label>{t('web.intro')}</label>
    <ul className="web-list-rows">{lists.map((entry, i) => editing === i
      ? <li key={entry.url}><Editor initial={entry} busy={busy} onPreview={onPreview} onCancel={() => setEditing(null)} onDone={e => save(lists.map((x, j) => j === i ? e : x))}/></li>
      : <li key={entry.url}><span><strong>{entry.name || entry.url}</strong><small>{entry.url}</small></span>
        <button className="icon-button" title={t('common.edit')} disabled={editing !== null} onClick={() => setEditing(i)}><Pencil size={14}/></button>
        <button className="icon-button" title={t('common.delete')} disabled={busy || editing !== null} onClick={() => { if (confirm(t('web.confirmDelete', { name: entry.name || entry.url }))) save(lists.filter((_, j) => j !== i)) }}><Trash2 size={14}/></button>
      </li>)}</ul>
    {editing === lists.length
      ? <Editor initial={blank} busy={busy} onPreview={onPreview} onCancel={() => setEditing(null)} onDone={e => save([...lists, e])}/>
      : <div className="actions"><button disabled={editing !== null} onClick={() => setEditing(lists.length)}><Plus size={14}/>{t('web.add')}</button><button onClick={() => { setEditing(null); setOpen(false) }}>{t('web.collapse')}</button></div>}
  </div>
}
