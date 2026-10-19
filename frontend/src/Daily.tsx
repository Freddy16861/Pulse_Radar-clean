import { useEffect, useState } from 'react'
import { ArrowUpRight, Newspaper, RefreshCw } from 'lucide-react'

type Development = { event_id: string; title: string; url: string; platforms: string[]; tier: string | null }
type Entry = {
  story_id: string; event_id: string; title: string; original_title?: string; what?: string; why?: string; category?: string | null; url: string
  tier: string | null; tier_label?: string | null; source: string | null; platforms: string[]; sources: number; reports?: number
  official?: boolean; follow_up: boolean; importance: number; developments: Development[]; reason?: string
}
type Edition = { edition_date: string; window_start: string; window_end: string; created_at: string; headline: Entry | null; highlights: string[]; items: Entry[]; flash: Entry[]; stats: { reports: number; stories: number; entries: number } }
type Listing = { edition_date: string; items: number; flash: number }
type Props = { stamp: (date: string | null) => string; platforms: Record<string, string>; onOpen: (eventId: string) => void }

const reasons: Record<string, string> = { follow_up: '近 7 期报过', source_cap: '同一来源已有 2 条', overflow: '' }

// Rule-based daily report (backend/app/daily.py): laid out by fixed rules, no model call.
export function Daily({ stamp, platforms, onOpen }: Props) {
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
    <div className="page-title"><div><div className="eyebrow">DAILY REPORT · RULES</div><h1>规则日报</h1>
      <p className="muted">{data ? `${data.edition_date} 期 · 覆盖 ${local(data.window_start)} 至 ${local(data.window_end)} · 新报道 ${data.stats.reports} 条，归为 ${data.stats.stories} 件事` : '每天 08:00 出刊，覆盖前一天 08:00 到当天 08:00；按固定规则编排，不调用模型。'}</p></div>
      <div className="daily-actions">{list.length > 1 && <select aria-label="选择刊期" value={edition} onChange={e => setEdition(e.target.value)}><option value="latest">最新一期</option>{list.map(d => <option key={d.edition_date} value={d.edition_date}>{d.edition_date}（{d.items} 条）</option>)}</select>}<button disabled={busy} onClick={check}><RefreshCw size={15}/>检查新刊</button></div></div>
    {!data ? <div className="empty"><Newspaper size={36}/><h3>{missing ? '还没有日报' : '正在读取日报…'}</h3><p>日报每天 08:00 后自动生成（每半小时检查一次，停机错过的会补上）。一件事一条，取报道最多的那条里等级最高的来源；最近 7 期报过的事件，只有当事方有新动作或 4 个以上来源报道时才再进正文。</p></div> : <>
      {!data.items.length && <div className="empty"><Newspaper size={32}/><h3>这一期没有达到门槛的事件</h3><p>这段时间里的新线索都没有达到对应信源等级的相关度门槛。</p></div>}
      <ol className="daily-items">{data.items.map((item, i) => <li key={item.story_id} className={i === 0 ? 'daily-item lead' : data.highlights.includes(item.event_id) ? 'daily-item highlight' : 'daily-item'}>
        <div className="daily-top">{i === 0 ? <span className="daily-label">头条</span> : i < 4 ? <span className="daily-label">今日看点</span> : <span className="daily-index">{i + 1}</span>}
          {item.category && <span className="category-tag">{item.category}</span>}{item.tier_label && <span className={`tag tier ${item.tier}`}>{item.tier_label}</span>}{item.follow_up && <span className="tag">跟进</span>}
          <span className="muted">{item.sources} 个独立来源{item.reports && item.reports > 1 ? ` · ${item.reports} 条新报道` : ''}</span></div>
        <button className="daily-title" onClick={() => onOpen(item.event_id)}>{item.title}</button>
        {item.what && <p className="daily-what">{item.what}</p>}
        <div className="daily-source"><span>{item.source}</span>{item.platforms.map(p => <span key={p} className={`platform ${p}`}>{name(p)}</span>)}<a href={item.url} target="_blank" rel="noreferrer">原文 <ArrowUpRight size={12}/></a></div>
        {item.developments.length > 0 && <ul className="daily-developments">{item.developments.map(d => <li key={d.event_id}>{d.platforms.map(p => <span key={p} className={`platform ${p}`}>{name(p)}</span>)}<button className="text-button" onClick={() => onOpen(d.event_id)}>{d.title}</button><a href={d.url} target="_blank" rel="noreferrer" aria-label={`打开 ${d.title} 原文`}><ArrowUpRight size={12}/></a></li>)}</ul>}
      </li>)}</ol>
      {data.flash.length > 0 && <section className="panel daily-flash"><h2>快讯</h2><ul>{data.flash.map(f => <li key={f.story_id}><button className="text-button" onClick={() => onOpen(f.event_id)}>{f.title}</button><small className="muted">{[f.source, f.reason ? reasons[f.reason] : ''].filter(Boolean).join(' · ')}</small><a href={f.url} target="_blank" rel="noreferrer" aria-label={`打开 ${f.title} 原文`}><ArrowUpRight size={12}/></a></li>)}</ul></section>}
      <p className="footnote">规则日报 {data.edition_date} 期，{stamp(data.created_at)} 生成，不经过模型：标题和说明来自每条线索的 AI 加工结果，入选按信源等级的相关度门槛（官方一手 60、准官方 65、其余 76），同一来源最多 2 条，正文最多 12 条、快讯最多 10 条。</p>
    </>}
  </>
}
