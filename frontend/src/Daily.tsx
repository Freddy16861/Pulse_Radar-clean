import { READ_ONLY } from './access'
import { useEffect, useState } from 'react'
import { ArrowUpRight, Newspaper, RefreshCw } from 'lucide-react'
import { t, tOr, useLang } from './i18n'
import { tr } from './i18n/translate'
import { catName, tierName } from './labels'

type Development = { event_id: string; title: string; url: string; platforms: string[]; tier: string | null }
type Entry = {
  story_id: string; event_id: string; title: string; original_title?: string; what?: string; why?: string; category?: string | null; url: string
  tier: string | null; tier_label?: string | null; source: string | null; platforms: string[]; sources: number; reports?: number
  official?: boolean; follow_up: boolean; importance: number; developments: Development[]; reason?: string
}
type Edition = { edition_date: string; window_start: string; window_end: string; created_at: string; headline: Entry | null; highlights: string[]; items: Entry[]; flash: Entry[]; stats: { reports: number; stories: number; entries: number } }
type Listing = { edition_date: string; items: number; flash: number }
type Props = { stamp: (date: string | null) => string; platforms: Record<string, string>; onOpen: (eventId: string) => void }

// Rule-based daily report (backend/app/daily.py): laid out by fixed rules, no model call.
export function Daily({ stamp, platforms, onOpen }: Props) {
  useLang()
  const [list, setList] = useState<Listing[]>([])
  const [edition, setEdition] = useState('latest')
  const [data, setData] = useState<Edition | null>(null)
  const [missing, setMissing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/daily', { signal: controller.signal }).then(r => r.ok ? r.json() : []).then(setList).catch(() => {})
    fetch(`/api/daily/${edition}`, { signal: controller.signal })
      .then(r => r.status === 404 ? null : r.ok ? r.json() : Promise.reject(new Error()))
      .then(d => { setData(d); setMissing(!d) }).catch(() => {})
    return () => controller.abort()
  }, [edition, tick])
  const name = (p: string) => platforms[p] || p
  const check = () => { setBusy(true); fetch('/api/daily', { method: 'POST' }).finally(() => { setBusy(false); setTick(t => t + 1) }) }
  const local = (iso: string) => stamp(iso)
  return <>
    <div className="page-title"><div><div className="eyebrow">DAILY REPORT · RULES</div><h1>{t('brief.daily')}</h1>
      <p className="muted">{data ? t('daily.meta', { date: data.edition_date, from: local(data.window_start), to: local(data.window_end), reports: data.stats.reports, stories: data.stats.stories }) : t('daily.metaEmpty')}</p></div>
      <div className="daily-actions">{list.length > 1 && <select aria-label={t('daily.editionAria')} value={edition} onChange={e => setEdition(e.target.value)}><option value="latest">{t('daily.latest')}</option>{list.map(d => <option key={d.edition_date} value={d.edition_date}>{t('daily.editionOption', { date: d.edition_date, n: d.items })}</option>)}</select>}<button hidden={READ_ONLY} disabled={busy} onClick={check}><RefreshCw size={15}/>{t('daily.check')}</button></div></div>
    {!data ? <div className="empty"><Newspaper size={36}/><h3>{missing ? t('daily.none') : t('daily.loading')}</h3><p>{t('daily.emptyText')}</p></div> : <>
      {!data.items.length && <div className="empty"><Newspaper size={32}/><h3>{t('daily.noItemsTitle')}</h3><p>{t('daily.noItemsText')}</p></div>}
      <ol className="daily-items">{data.items.map((item, i) => <li key={item.story_id} className={i === 0 ? 'daily-item lead' : data.highlights.includes(item.event_id) ? 'daily-item highlight' : 'daily-item'}>
        <div className="daily-top">{i === 0 ? <span className="daily-label">{t('daily.headline')}</span> : i < 4 ? <span className="daily-label">{t('daily.highlight')}</span> : <span className="daily-index">{i + 1}</span>}
          {item.category && <span className="category-tag">{catName(item.category)}</span>}{item.tier && <span className={`tag tier ${item.tier}`}>{tierName(item.tier)}</span>}{item.follow_up && <span className="tag">{t('daily.followUp')}</span>}
          <span className="muted">{t('daily.sources', { n: item.sources })}{item.reports && item.reports > 1 ? t('daily.newReports', { n: item.reports }) : ''}</span></div>
        <button className="daily-title" onClick={() => onOpen(item.event_id)}>{tr(item.title)}</button>
        {item.what && <p className="daily-what">{tr(item.what)}</p>}
        <div className="daily-source"><span>{tr(item.source)}</span>{item.platforms.map(p => <span key={p} className={`platform ${p}`}>{name(p)}</span>)}<a href={item.url} target="_blank" rel="noreferrer">{t('common.original')} <ArrowUpRight size={12}/></a></div>
        {item.developments.length > 0 && <ul className="daily-developments">{item.developments.map(d => <li key={d.event_id}>{d.platforms.map(p => <span key={p} className={`platform ${p}`}>{name(p)}</span>)}<button className="text-button" onClick={() => onOpen(d.event_id)}>{tr(d.title)}</button><a href={d.url} target="_blank" rel="noreferrer" aria-label={t('link.openAria', { title: d.title })}><ArrowUpRight size={12}/></a></li>)}</ul>}
      </li>)}</ol>
      {data.flash.length > 0 && <section className="panel daily-flash"><h2>{t('daily.flash')}</h2><ul>{data.flash.map(f => <li key={f.story_id}><button className="text-button" onClick={() => onOpen(f.event_id)}>{tr(f.title)}</button><small className="muted">{[tr(f.source), f.reason ? tOr(`daily.reason.${f.reason}`, f.reason) : ''].filter(Boolean).join(' · ')}</small><a href={f.url} target="_blank" rel="noreferrer" aria-label={t('link.openAria', { title: f.title })}><ArrowUpRight size={12}/></a></li>)}</ul></section>}
      <p className="footnote">{t('daily.footnote', { date: data.edition_date, time: stamp(data.created_at) })}</p>
    </>}
  </>
}
