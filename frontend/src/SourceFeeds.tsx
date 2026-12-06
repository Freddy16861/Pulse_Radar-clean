import { useState } from 'react'
import { Download, Save, Search, Upload } from 'lucide-react'
import { PreviewResult, type Preview } from './FeedPreview'
import { t, tOr, useLang } from './i18n'

type Tiered = { tier?: string }
type FeedConfig = { channels?: ({ id: string; name: string } & Tiered)[]; feeds?: ({ url: string; name: string } & Tiered)[]; subreddits?: { name: string }[]; accounts?: ({ name: string } & Tiered)[] }
type OpmlEntry = { url: string; name: string; reason?: string }
export type OpmlResult = { dry_run: boolean; found: number; total: number; added: OpmlEntry[]; duplicates: OpmlEntry[]; rejected: OpmlEntry[] }
type Props = { platform: string; config: FeedConfig; busy: boolean; onSave: (patch: FeedConfig) => Promise<void>; onPreview?: (url: string) => Promise<Preview>
  opml?: { exportHref: string; run: (text: string, dryRun: boolean) => Promise<OpmlResult>; onImported: () => void } }

// OPML: append the feeds of a reader's export (dry run first), or download the current list.
function OpmlTools({ opml }: { opml: NonNullable<Props['opml']> }) {
  const [text, setText] = useState('')
  const [plan, setPlan] = useState<OpmlResult | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const pick = (file: File | undefined) => {
    if (!file) return
    setError(''); setPlan(null); setLoading(true)
    file.text().then(content => { setText(content); return opml.run(content, true) }).then(setPlan).catch(e => setError((e as Error).message)).finally(() => setLoading(false))
  }
  return <div className="feed-preview opml-tools">
    <div className="actions">
      <label className="file-button"><Upload size={14}/>{loading ? t('opml.reading') : t('opml.import')}<input type="file" accept=".opml,.xml,text/xml,text/x-opml" onChange={e => { pick(e.target.files?.[0]); e.target.value = '' }}/></label>
      <a className="button-link" href={opml.exportHref} download><Download size={14}/>{t('opml.export')}</a>
    </div>
    {error && <p className="error-text">{error}</p>}
    {plan && <div className="preview-result">
      <p className="preview-summary">{t('opml.summary', { found: plan.found, added: plan.added.length, dup: plan.duplicates.length, rej: plan.rejected.length })}{plan.added.length > 0 && t('opml.total', { n: plan.total })}</p>
      {plan.rejected.length > 0 && <><p className="muted small">{t('opml.rejectedHead')}</p><ul>{plan.rejected.map(r => <li key={r.url}><code>{r.url}</code> · {tOr(`opml.refused.${r.reason}`, r.reason || '')}</li>)}</ul></>}
      {plan.added.length > 0 && <details><summary>{t('opml.addedHead')}</summary><ul>{plan.added.map(a => <li key={a.url}>{a.name || a.url} · <code>{a.url}</code></li>)}</ul></details>}
      <div className="actions">
        {plan.added.length > 0 && <button className="primary" disabled={loading} onClick={() => { setLoading(true); opml.run(text, false).then(() => { setPlan(null); opml.onImported() }).catch(e => setError((e as Error).message)).finally(() => setLoading(false)) }}>{t('opml.confirm', { n: plan.added.length })}</button>}
        <button onClick={() => setPlan(null)}>{t('common.cancel')}</button>
      </div>
    </div>}
  </div>
}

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
    : platform === 'instagram_accounts' || platform === 'x_accounts'
      ? (config.accounts || []).map(a => a.name + tierTag(a)).join('\n')
      : (config.feeds || []).map(f => `${f.url} ${f.name}`.trim() + tierTag(f)).join('\n')

function parse(platform: string, text: string): FeedConfig | string {
  const lines = text.split('\n').map(l => l.trim()).filter(Boolean)
  if (platform === 'youtube') {
    const channels = []
    for (const raw of lines) {
      const [line, tier] = splitTier(raw)
      const id = line.match(/UC[\w-]{22}/)?.[0]
      if (!id) return t('feed.err.channel', { line })
      channels.push({ id, name: line.replace(/\S*UC[\w-]{22}\S*/, '').trim(), tier })
    }
    return { channels }
  }
  if (platform === 'reddit') {
    const subreddits = []
    for (const line of lines) {
      const name = line.replace(/^(https?:\/\/(www\.)?reddit\.com)?\/?(r\/)?/i, '').replace(/\/.*$/, '')
      if (!/^[A-Za-z0-9_]{2,21}$/.test(name)) return t('feed.err.sub', { line })
      subreddits.push({ name })
    }
    if (subreddits.length > 24) return t('feed.err.maxSubs')
    return { subreddits }
  }
  if (platform === 'instagram_accounts') {
    const accounts = []
    for (const raw of lines) {
      const [line, tier] = splitTier(raw)
      const name = line.replace(/^(https?:\/\/(www\.)?instagram\.com)?\/?@?/i, '').replace(/\/.*$/, '')
      if (!/^[A-Za-z0-9._]{1,30}$/.test(name)) return t('feed.err.account', { line })
      accounts.push({ name: name.toLowerCase(), tier })
    }
    if (accounts.length > 10) return t('feed.err.maxAccounts')
    return { accounts }
  }
  if (platform === 'x_accounts') {
    const accounts = []
    for (const raw of lines) {
      const [line, tier] = splitTier(raw)
      const name = line.replace(/^(https?:\/\/(www\.)?(x|twitter)\.com)?\/?@?/i, '').replace(/\/.*$/, '')
      if (!/^[A-Za-z0-9_]{1,15}$/.test(name)) return t('feed.err.account', { line })
      accounts.push({ name, tier })
    }
    if (accounts.length > 20) return t('feed.err.maxXAccounts')
    return { accounts }
  }
  const feeds = []
  for (const raw of lines) {
    const [line, tier] = splitTier(raw)
    const [url, ...name] = line.split(/\s+/)
    if (!url.startsWith('https://')) return t('feed.err.https', { line })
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
      <input aria-label={t('feed.tryAria')} value={url} placeholder={t('feed.tryPlaceholder')} onChange={e => { setUrl(e.target.value); setPreview(null); setError('') }} onKeyDown={e => { if (e.key === 'Enter' && url.trim().startsWith('https://')) run() }}/>
      <button disabled={loading || !url.trim().startsWith('https://')} onClick={run}><Search size={14}/>{loading ? t('feed.trying') : t('feed.try')}</button>
    </div>
    {error && <p className="error-text">{error}</p>}
    {preview && <>
      <PreviewResult preview={preview}/>
      <button onClick={() => { onAdd(`${url.trim()} ${preview.title || ''}`.trim()); setUrl(''); setPreview(null) }}>{t('feed.add')}</button>
    </>}
  </div>
}

export function SourceFeeds({ platform, config, busy, onSave, onPreview, opml }: Props) {
  useLang()
  const [open, setOpen] = useState(false)
  const [text, setText] = useState(() => toText(platform, config))
  const [error, setError] = useState('')
  const count = platform === 'youtube' ? config.channels?.length || 0 : platform === 'reddit' ? config.subreddits?.length || 0 : platform === 'instagram_accounts' || platform === 'x_accounts' ? config.accounts?.length || 0 : config.feeds?.length || 0
  const kind = platform === 'youtube' || platform === 'reddit' || platform === 'instagram_accounts' || platform === 'x_accounts' ? platform : 'rss'
  if (!open) return <button className="text-button feed-toggle" onClick={() => { setText(toText(platform, config)); setOpen(true) }}>{t(`feed.toggle.${kind}`, { n: count })}</button>
  return <div className="feed-editor">
    <label htmlFor={`feeds-${platform}`}>{t(`feed.label.${kind}`)}{platform !== 'reddit' && t('feed.tierHint')}</label>
    <textarea id={`feeds-${platform}`} value={text} rows={Math.min(10, Math.max(4, text.split('\n').length + 1))} onChange={e => { setText(e.target.value); setError('') }}/>
    {error && <p className="error-text">{error}</p>}
    {platform === 'rss' && opml && <OpmlTools opml={{ ...opml, onImported: () => { setOpen(false); opml.onImported() } }}/>}
    {platform === 'rss' && onPreview && <TryFeed onPreview={onPreview} onAdd={line => setText(t => (t.trim() ? t.trimEnd() + '\n' : '') + line)}/>}
    <div className="actions"><button disabled={busy} onClick={() => {
      const patch = parse(platform, text)
      if (typeof patch === 'string') { setError(patch); return }
      void onSave(patch).then(() => setOpen(false)).catch(() => {})
    }}><Save size={14}/>{t('common.save')}</button><button onClick={() => setOpen(false)}>{t('common.cancel')}</button></div>
  </div>
}
