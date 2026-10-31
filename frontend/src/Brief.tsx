import { useEffect, useState } from 'react'
import { ArrowUpRight, Bookmark, Flame, RefreshCw, Sparkles } from 'lucide-react'
import { metricText } from './signals'
import { Daily } from './Daily'
import { t, useLang } from './i18n'
import { tr } from './i18n/translate'
import { catName } from './labels'

type BriefSignal = { id: string; platform: string; title: string; canonical_url: string; byline: string | null; metrics?: Record<string, number> }
type BriefEvent = { id: string; title: string; platforms: string[]; signals: BriefSignal[]; feedback: { action: string }[]; insight_json: { title_zh: string; what: string } | null }
type Topic = { title: string; summary: string; why: string; signals_note: string; angles: string[]; value: '高' | '中' | '低'; score: number; category: string; lead_event_id: string; events: BriefEvent[] }
type BriefData = { id: string; created_at: string; model_name: string; headline: string; candidate_count: number; platforms: string[]; topics: Topic[]; others: BriefEvent[] }
type Props = {
  stamp: (date: string | null) => string
  platforms: Record<string, string>
  refreshKey: string | undefined
  busy: boolean
  onGenerate: () => void
  onOpen: (eventId: string) => void
  onResearch: (eventId: string) => void
  onSave: (event: BriefEvent) => void
}

const valueClass = { 高: 'high', 中: 'mid', 低: 'low' }

export function Brief({ stamp, platforms, refreshKey, busy, onGenerate, onOpen, onResearch, onSave }: Props) {
  useLang()
  const [brief, setBrief] = useState<BriefData | null>(null)
  const [missing, setMissing] = useState(false)
  const [category, setCategory] = useState('')
  // AI brief or the rule-based daily report; without an AI brief (the model unavailable) the daily report shows first.
  const [mode, setMode] = useState<'ai' | 'daily'>('ai')
  const [chosen, setChosen] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/briefs/latest', { signal: controller.signal })
      .then(r => r.status === 404 ? null : r.ok ? r.json() : Promise.reject(new Error()))
      .then(d => { setBrief(d); setMissing(!d); if (!d && !chosen) setMode('daily') })
      .catch(() => {})
    return () => controller.abort()
  }, [refreshKey])
  const categories = brief ? Object.entries(brief.topics.reduce<Record<string, number>>((acc, t) => ({ ...acc, [t.category]: (acc[t.category] || 0) + 1 }), {})) : []
  const shown = brief?.topics.filter(t => !category || t.category === category) || []
  const stale = brief && Date.now() - new Date(brief.created_at).getTime() > 24 * 3600 * 1000
  const switcher = <div className="chips brief-mode" role="group" aria-label={t('brief.modeAria')}>{([['ai', t('brief.ai')], ['daily', t('brief.daily')]] as const).map(([key, label]) => <button key={key} className={mode === key ? 'chip selected' : 'chip'} aria-pressed={mode === key} onClick={() => { setMode(key); setChosen(true) }}>{label}</button>)}</div>
  if (mode === 'daily') return <div className="brief">{switcher}<Daily stamp={stamp} platforms={platforms} onOpen={onOpen}/></div>
  return <div className="brief">
    {switcher}
    {stale && <div className="notice-line">{t('brief.staleBefore')}<button className="text-button" onClick={() => { setMode('daily'); setChosen(true) }}>{t('brief.daily')}</button>{t('brief.staleAfter')}</div>}
    <div className="page-title"><div><div className="eyebrow">DAILY BRIEF</div><h1>{t('nav.brief')}</h1>
      <p className="muted">{brief ? t('brief.meta', { time: stamp(brief.created_at), platforms: brief.platforms.length, count: brief.candidate_count, topics: brief.topics.length }) : t('brief.metaEmpty')}</p></div>
      <button disabled={busy} onClick={onGenerate}><RefreshCw size={15}/>{brief ? t('brief.regen') : t('brief.gen')}</button></div>
    {!brief ? <div className="empty"><Sparkles size={36}/><h3>{missing ? t('brief.none') : t('brief.loading')}</h3><p>{t('brief.emptyText')}</p></div> : <>
      {brief.headline && <div className="brief-headline"><Flame size={18}/><p>{tr(brief.headline)}</p></div>}
      <div className="chips category-chips">{[['', brief.topics.length] as const, ...categories].map(([name, count]) => <button key={name} className={category === name ? 'chip selected' : 'chip'} onClick={() => setCategory(name)}>{name ? catName(name) : t('brief.allTopics')}<small>{count}</small></button>)}</div>
      <div className="brief-topics">{shown.map(topic => {
        const lead = topic.events.find(e => e.id === topic.lead_event_id) || topic.events[0]
        const saved = lead?.feedback.some(f => f.action === 'saved')
        const platformCount = new Set(topic.events.flatMap(e => e.platforms)).size
        return <article className="topic-card" key={topic.title + topic.lead_event_id}>
          <div className="topic-top"><span className="category-tag">{catName(topic.category)}</span><span className="topic-heat"><span className={`value-badge ${valueClass[topic.value]}`}>{t('brief.valueLabel', { v: t(`brief.value.${valueClass[topic.value]}`) })}</span><Flame size={13}/>{t('brief.platformsCount', { platforms: platformCount, events: topic.events.length })}</span></div>
          <h2 className="topic-title">{tr(topic.title)}</h2>
          <p className="topic-summary">{tr(topic.summary)}</p>
          {topic.why && <div className="topic-row"><span>{t('brief.why')}</span><p>{tr(topic.why)}</p></div>}
          {topic.signals_note && <div className="topic-row"><span>{t('brief.signals')}</span><p>{tr(topic.signals_note)}</p></div>}
          {topic.angles.length > 0 && <div className="topic-row"><span>{t('brief.angles')}</span><p className="angles">{topic.angles.map(a => <em key={a}>{tr(a)}</em>)}</p></div>}
          <div className="topic-sources">{topic.events.flatMap(e => e.signals.map(s => <a key={s.id} href={s.canonical_url} target="_blank" rel="noreferrer" title={tr(s.title)}>
            <b>{platforms[s.platform] || s.platform}</b>{[s.byline, ...metricText(s).slice(0, 1)].filter(Boolean).join(' · ')}<ArrowUpRight size={11}/></a>))}</div>
          <div className="topic-actions">
            {lead && <button onClick={() => onOpen(lead.id)}>{t('brief.viewLead')}</button>}
            {lead && <button className="primary" disabled={busy} onClick={() => onResearch(lead.id)}><Sparkles size={14}/>{t('res.deep')}</button>}
            {lead && <button className={saved ? 'icon saved' : ''} onClick={() => onSave(lead)}><Bookmark size={14}/>{saved ? t('filter.saved') : t('act.save')}</button>}
            <span className="muted">{t('brief.aiNote')}</span>
          </div>
        </article>
      })}</div>
      {brief.others.length > 0 && <section className="panel brief-others"><h2>{t('brief.othersTitle')}</h2><p className="muted">{t('brief.othersNote')}</p>
        {brief.others.map(e => <button key={e.id} className="other-row" onClick={() => onOpen(e.id)}>
          <span className="other-platforms">{e.platforms.map(p => platforms[p] || p).join(' / ')}</span>
          <strong>{tr(e.insight_json?.title_zh) || e.title}</strong>{e.insight_json && <small>{tr(e.insight_json.what)}</small>}</button>)}
      </section>}
      <p className="footnote">{t('brief.footnote', { model: brief.model_name })}</p>
    </>}
  </div>
}
