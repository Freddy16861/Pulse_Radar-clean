import { useEffect, useState } from 'react'
import { ArrowUpRight, Check, Clapperboard, RefreshCw, Sparkles, ThumbsDown, ThumbsUp } from 'lucide-react'
import { metricText } from './signals'
import { t, useLang } from './i18n'
import { tr } from './i18n/translate'

type PickSignal = { id: string; platform: string; title: string; canonical_url: string; byline: string | null; metrics?: Record<string, number> }
type PickEvent = { id: string; title: string; platforms: string[]; signals: PickSignal[] }
type Verdict = 'want' | 'skip' | 'done' | null
type Scores = { breakthrough?: number; demo?: number; explainable?: number; ai?: number; heat?: number; kind?: string }
type Pick = { title: string; what: string; breakthrough: string; principles: string[]; format: string; caveat: string; lead_event_id: string; final: number; scores: Scores; verdict: Verdict; events: PickEvent[] }
type Report = { id: string; created_at: string; candidate_count: number; screened: number; detailed: number; failed_batches: number; picks: Pick[] }
type Props = {
  readOnly?: boolean
  stamp: (date: string | null) => string
  platforms: Record<string, string>
  refreshKey: string | undefined
  busy: boolean
  onGenerate: () => void
  onOpen: (eventId: string) => void
  onResearch: (eventId: string) => void
}

// Backend formats are fixed Chinese labels (topics.FORMATS); the UI shows them in the chosen language.
const FORMAT_KEYS: Record<string, string> = { 科技热点拆解: 'news', 网页作品拆解: 'web', 实拍叠加讲解: 'footage', AI概念科普: 'explainer' }
const scoreClass = (n: number) => n >= 70 ? 'high' : n >= 50 ? 'mid' : 'low'

export function Topics({ readOnly = false, stamp, platforms, refreshKey, busy, onGenerate, onOpen, onResearch }: Props) {
  useLang()
  const [report, setReport] = useState<Report | null>(null)
  const [missing, setMissing] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/topics/latest', { signal: controller.signal })
      .then(r => r.status === 404 ? null : r.ok ? r.json() : Promise.reject(new Error()))
      .then(d => { setReport(d); setMissing(!d) })
      .catch(() => {})
    return () => controller.abort()
  }, [refreshKey])
  async function judge(pick: Pick, verdict: Exclude<Verdict, null>) {
    const next = pick.verdict === verdict ? 'reset' : verdict
    setError('')
    const r = await fetch(`/api/topics/${pick.lead_event_id}/verdict`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ verdict: next }) })
    if (!r.ok) { setError(t('topics.verdictFailed')); return }
    setReport(current => current && { ...current, picks: current.picks.map(p => p.lead_event_id === pick.lead_event_id ? { ...p, verdict: next === 'reset' ? null : next } : p) })
  }
  const verdictButtons: [Exclude<Verdict, null>, typeof ThumbsUp][] = [['want', ThumbsUp], ['skip', ThumbsDown], ['done', Check]]
  return <div className="brief topics">
    <div className="page-title"><div><div className="eyebrow">TOPIC RADAR</div><h1>{t('nav.topics')}</h1>
      <p className="muted">{report ? t('topics.meta', { time: stamp(report.created_at), count: report.candidate_count, screened: report.screened, detailed: report.detailed, picks: report.picks.length }) : t('topics.desc')}</p></div>
      <button hidden={readOnly} disabled={busy} onClick={onGenerate}><RefreshCw size={15}/>{report ? t('topics.rerun') : t('topics.run')}</button></div>
    {error && <div className="notice-line error-text">{error}</div>}
    {!report ? <div className="empty"><Clapperboard size={36}/><h3>{missing ? t('topics.none') : t('topics.loading')}</h3><p>{t('topics.emptyText')}</p></div> : <>
      <p className="muted topics-howto">{t('topics.howto')}</p>
      <div className="brief-topics">{report.picks.map(pick => {
        const lead = pick.events.find(e => e.id === pick.lead_event_id) || pick.events[0]
        const s = pick.scores
        const format = FORMAT_KEYS[pick.format]
        return <article className={`topic-card ${pick.verdict ? `verdict-${pick.verdict}` : ''}`} key={pick.lead_event_id}>
          <div className="topic-top"><span className="category-tag">{format ? t(`topics.format.${format}`) : tr(pick.format)}</span>
            <span className="topic-heat"><span className={`value-badge ${scoreClass(pick.final)}`}>{t('topics.score', { n: Math.round(pick.final) })}</span>{s.kind && t(`topics.kind.${s.kind}`)}</span></div>
          <h2 className="topic-title">{tr(pick.title)}</h2>
          <p className="topic-summary">{tr(pick.what)}</p>
          {pick.breakthrough && <div className="topic-row"><span>{t('topics.breakthrough')}</span><p>{tr(pick.breakthrough)}</p></div>}
          {pick.principles.length > 0 && <div className="topic-row"><span>{t('topics.principles')}</span><p className="angles">{pick.principles.map(p => <em key={p}>{tr(p)}</em>)}</p></div>}
          {pick.caveat && <div className="topic-row"><span>{t('topics.caveat')}</span><p>{tr(pick.caveat)}</p></div>}
          <div className="topic-row"><span>{t('topics.parts')}</span><p className="muted">{t('topics.partsLine', { b: s.breakthrough ?? '-', d: s.demo ?? '-', e: s.explainable ?? '-', h: s.heat ?? '-', a: s.ai ?? '-' })}</p></div>
          <div className="topic-sources">{pick.events.flatMap(e => e.signals.map(sig => <a key={sig.id} href={sig.canonical_url} target="_blank" rel="noreferrer" title={tr(sig.title)}>
            <b>{platforms[sig.platform] || sig.platform}</b>{[sig.byline, ...metricText(sig).slice(0, 1)].filter(Boolean).join(' · ')}<ArrowUpRight size={11}/></a>))}</div>
          <div className="topic-actions">
            {!readOnly && verdictButtons.map(([v, Icon]) => <button key={v} className={pick.verdict === v ? `verdict on ${v}` : 'verdict'} aria-pressed={pick.verdict === v} disabled={busy} onClick={() => void judge(pick, v)}><Icon size={14}/>{t(`topics.${v}`)}</button>)}
            {lead && <button onClick={() => onOpen(lead.id)}>{t('brief.viewLead')}</button>}
            {!readOnly && lead && <button className="primary" disabled={busy} onClick={() => onResearch(lead.id)}><Sparkles size={14}/>{t('res.deep')}</button>}
          </div>
        </article>
      })}</div>
      <p className="muted topics-note">{t('topics.aiNote')}{report.failed_batches > 0 ? ' ' + t('topics.failedBatches', { n: report.failed_batches }) : ''}</p>
    </>}
  </div>
}
