import { useEffect, useState } from 'react'
import { ArrowUpRight, Bookmark, Flame, RefreshCw, Sparkles } from 'lucide-react'
import { metricText } from './signals'
import { Daily } from './Daily'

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
  const switcher = <div className="chips brief-mode" role="group" aria-label="简报类型">{([['ai', 'AI 今日简报'], ['daily', '规则日报']] as const).map(([key, label]) => <button key={key} className={mode === key ? 'chip selected' : 'chip'} aria-pressed={mode === key} onClick={() => { setMode(key); setChosen(true) }}>{label}</button>)}</div>
  if (mode === 'daily') return <div className="brief">{switcher}<Daily stamp={stamp} platforms={platforms} onOpen={onOpen}/></div>
  return <div className="brief">
    {switcher}
    {stale && <div className="notice-line">AI 简报已超过 24 小时没有更新（模型可能不可用），可以切换到<button className="text-button" onClick={() => { setMode('daily'); setChosen(true) }}>规则日报</button>查看。</div>}
    <div className="page-title"><div><div className="eyebrow">DAILY BRIEF</div><h1>今日简报</h1>
      <p className="muted">{brief ? `${stamp(brief.created_at)} 更新 · 从 ${brief.platforms.length} 个平台 ${brief.candidate_count} 条加工结果中整理出 ${brief.topics.length} 个话题` : '扫描、AI 加工完成后自动生成；也可以手动生成。'}</p></div>
      <button disabled={busy} onClick={onGenerate}><RefreshCw size={15}/>{brief ? '重新生成' : '生成简报'}</button></div>
    {!brief ? <div className="empty"><Sparkles size={36}/><h3>{missing ? '还没有简报' : '正在读取简报…'}</h3><p>简报会把各平台讲同一件事的内容合并成话题，写清发生了什么、为什么值得关注、可以怎么做。需要先完成一次扫描和 AI 加工。</p></div> : <>
      {brief.headline && <div className="brief-headline"><Flame size={18}/><p>{brief.headline}</p></div>}
      <div className="chips category-chips">{[['', brief.topics.length] as const, ...categories].map(([name, count]) => <button key={name} className={category === name ? 'chip selected' : 'chip'} onClick={() => setCategory(name)}>{name || '全部话题'}<small>{count}</small></button>)}</div>
      <div className="brief-topics">{shown.map(topic => {
        const lead = topic.events.find(e => e.id === topic.lead_event_id) || topic.events[0]
        const saved = lead?.feedback.some(f => f.action === 'saved')
        const platformCount = new Set(topic.events.flatMap(e => e.platforms)).size
        return <article className="topic-card" key={topic.title + topic.lead_event_id}>
          <div className="topic-top"><span className="category-tag">{topic.category}</span><span className="topic-heat"><span className={`value-badge ${valueClass[topic.value]}`}>选题价值 {topic.value}</span><Flame size={13}/>{platformCount} 个平台 · {topic.events.length} 条</span></div>
          <h2 className="topic-title">{topic.title}</h2>
          <p className="topic-summary">{topic.summary}</p>
          {topic.why && <div className="topic-row"><span>为什么重要</span><p>{topic.why}</p></div>}
          {topic.signals_note && <div className="topic-row"><span>热度与信号</span><p>{topic.signals_note}</p></div>}
          {topic.angles.length > 0 && <div className="topic-row"><span>可做角度</span><p className="angles">{topic.angles.map(a => <em key={a}>{a}</em>)}</p></div>}
          <div className="topic-sources">{topic.events.flatMap(e => e.signals.map(s => <a key={s.id} href={s.canonical_url} target="_blank" rel="noreferrer" title={s.title}>
            <b>{platforms[s.platform] || s.platform}</b>{[s.byline, ...metricText(s).slice(0, 1)].filter(Boolean).join(' · ')}<ArrowUpRight size={11}/></a>))}</div>
          <div className="topic-actions">
            {lead && <button onClick={() => onOpen(lead.id)}>查看线索</button>}
            {lead && <button className="primary" disabled={busy} onClick={() => onResearch(lead.id)}><Sparkles size={14}/>深度研究</button>}
            {lead && <button className={saved ? 'icon saved' : ''} onClick={() => onSave(lead)}><Bookmark size={14}/>{saved ? '已收藏' : '收藏'}</button>}
            <span className="muted">AI 根据来源标题、简介和数据整理，未核实事实</span>
          </div>
        </article>
      })}</div>
      {brief.others.length > 0 && <section className="panel brief-others"><h2>其他值得一看</h2><p className="muted">没有归入话题、但排序靠前的线索</p>
        {brief.others.map(e => <button key={e.id} className="other-row" onClick={() => onOpen(e.id)}>
          <span className="other-platforms">{e.platforms.map(p => platforms[p] || p).join(' / ')}</span>
          <strong>{e.insight_json?.title_zh || e.title}</strong>{e.insight_json && <small>{e.insight_json.what}</small>}</button>)}
      </section>}
      <p className="footnote">由 {brief.model_name} 合并与撰写。话题只综合各来源已给出的标题、简介与互动数据，不代表事实已核实；发布前请点"深度研究"或查看原文。</p>
    </>}
  </div>
}
