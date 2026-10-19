import { useEffect, useState } from 'react'
import { ArrowRight, Clock, Flame, GitMerge, ListChecks, TrendingUp } from 'lucide-react'

type Item = { id: string; title: string; category: string | null }
type Rising = { key: string; name: string; count: number; baseline: number | null; ratio: number | null; is_new: boolean; platforms: string[]; events: Item[]; daily: number[] }
type Momentum = Item & { platform: string; unit: string; value: number; delta: number; hours: number; rate: number; vs_typical: number }
type Lasting = Item & { days: number; platforms: string[]; first_seen_at: string }
type Hot = Item & { heat: number; heat_prev: number; trend: string; trend_pct: number | null; sources: number; platforms: string[]; reports: number }
type Stage = { key: string; label: string; count: number; events: Item[] }
type Insights = {
  ref_day: number | null; history_days: number; data_days: number[]; entities_ready: boolean
  rising: Rising[]; momentum: Momentum[]; long_running: Lasting[]; pipeline: Stage[]; hot: Hot[]
  resonance: { topics: { title: string; platforms: string[]; lead_event_id: string | null; event_count: number }[]; entities: { key: string; name: string; platforms: string[]; count: number }[] }
  status: { sources_enabled: number; sources_healthy: number; last_scan_at: string | null; last_brief_at: string | null; failed_tasks_24h: number; events_in_window: number; digested: number }
}
type Props = { stamp: (date: string | null) => string; platforms: Record<string, string>; onOpen: (eventId: string) => void; onEntity: (name: string) => void }

const compact = (n: number) => n >= 1e8 ? `${(n / 1e8).toFixed(1)}亿` : n >= 1e4 ? `${(n / 1e4).toFixed(1)}万` : Math.round(n).toLocaleString('zh-CN')
const ranges = [7, 14, 30]

// Daily mention counts as a tiny bar strip; the latest day is emphasized.
function Spark({ values }: { values: number[] }) {
  const max = Math.max(1, ...values)
  return <span className="spark" aria-hidden="true">{values.map((v, i) => <i key={i} style={{ height: `${Math.max(8, v / max * 100)}%` }} className={i === values.length - 1 ? 'last' : ''}/>)}</span>
}

export function Dashboard({ stamp, platforms, onOpen, onEntity }: Props) {
  const [days, setDays] = useState(7)
  const [data, setData] = useState<Insights | null>(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    const load = () => fetch(`/api/insights?days=${days}`, { signal: controller.signal })
      .then(r => r.ok ? r.json() : Promise.reject(new Error('趋势数据读取失败')))
      .then(d => { setData(d); setError('') })
      .catch(e => { if (e.name !== 'AbortError') setError(e.message) })
    void load()
    const timer = window.setInterval(load, 60000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [days])
  const name = (p: string) => platforms[p] || p
  const short = !data || data.history_days < 2
  return <>
    <div className="page-title"><div><div className="eyebrow">TRENDS</div><h1>趋势洞察</h1>
      <p className="muted">{data ? `什么在升温、什么涨得最快、什么在多个平台同时出现，以及你的选题进度。"今天"指最近 24 小时，已积累 ${data.history_days} 天数据。` : '正在读取…'}</p></div>
      <div className="chips seg" role="group" aria-label="统计范围">{ranges.map(r => <button key={r} className={days === r ? 'chip selected' : 'chip'} aria-pressed={days === r} onClick={() => setDays(r)}>近 {r} 天</button>)}</div></div>
    {error && <div className="alert" role="alert">{error}</div>}
    {data && !data.entities_ready && <div className="notice">公司、模型、产品名称会在下一次 AI 加工后提取出来；之前加工过的线索也会自动补提取一次。</div>}
    {data && <div className="insight-grid">
      <section className="panel insight-block">
        <h2><TrendingUp size={18}/>升温最快的公司 / 模型 / 产品</h2>
        <p className="muted">{short ? '今天被多条线索提到的名称；积累两天以上数据后会显示与过去的对比。' : '今天提到它的线索数，对比之前每天的平均数。'}</p>
        {!data.rising.length ? <p className="block-empty">还没有被两条以上线索同时提到的名称。</p> : data.rising.map(r => <div className="trend-row" key={r.key}>
          <div className="trend-main">
            <button className="link-button strong" onClick={() => onEntity(r.name)} title="在全部线索里查看">{r.name}</button>
            <span className="trend-meta">{r.count} 条线索 · {r.platforms.map(name).join(' / ')}</span>
            <button className="link-button small" onClick={() => setOpen(open === r.key ? null : r.key)}>{open === r.key ? '收起' : '看看是哪些'}</button>
            {open === r.key && <ul className="trend-samples">{r.events.map(e => <li key={e.id}><button className="link-button" onClick={() => onOpen(e.id)}>{e.title}</button></li>)}</ul>}
          </div>
          {data.data_days.length > 1 && <Spark values={r.daily}/>}
          <span className={`trend-badge ${r.is_new ? 'new' : r.ratio && r.ratio >= 1.5 ? 'up' : ''}`}>{r.is_new ? '新出现' : r.ratio ? `${r.ratio} 倍` : `${r.count} 条`}</span>
        </div>)}
      </section>

      <section className="panel insight-block">
        <h2><Flame size={18}/>事件热度</h2>
        <p className="muted">至少两个独立来源报道的事件。热度 = 48 小时内的独立来源，每个来源只算一次、每 24 小时减半；和 6 小时前相比涨得快的标"上升"，6 小时内新出现的标"新"。</p>
        {!data.hot?.length ? <p className="block-empty">最近 48 小时还没有被两个以上独立来源同时报道的事件。</p> : data.hot.map(h => <div className="trend-row" key={h.id}>
          <div className="trend-main">
            <button className="link-button strong" onClick={() => onOpen(h.id)}>{h.title}</button>
            <span className="trend-meta">{h.sources} 个独立来源 · {h.platforms.map(name).join(' / ')}{h.reports > 1 ? ` · 合并 ${h.reports} 条报道` : ''}</span>
          </div>
          <span className={`trend-badge ${h.trend === 'new' ? 'new' : h.trend === 'rising' ? 'up' : ''}`} title={`热度 ${h.heat}，6 小时前 ${h.heat_prev}`}>{h.trend === 'new' ? '新' : h.trend === 'rising' ? `上升${h.trend_pct != null ? ' +' + h.trend_pct + '%' : ''}` : `热度 ${h.heat.toFixed(1)}`}</span>
        </div>)}
      </section>

      <section className="panel insight-block">
        <h2><Flame size={18}/>增速最快</h2>
        <p className="muted">两次扫描之间关注度涨得最快的线索，按各平台平时的增长速度比较。</p>
        {!data.momentum.length ? <p className="block-empty">同一条线索要被扫描到两次以上才能算增速，下次扫描后会出现。</p> : data.momentum.map(m => <div className="trend-row" key={m.id + m.platform}>
          <div className="trend-main">
            <button className="link-button strong" onClick={() => onOpen(m.id)}>{m.title}</button>
            <span className="trend-meta"><span className={`platform ${m.platform}`}>{name(m.platform)}</span> 当前 {compact(m.value)} {m.unit} · {m.hours} 小时内 +{compact(m.delta)}</span>
          </div>
          <span className="trend-badge up" title={`约每小时 +${compact(m.rate)} ${m.unit}`}>{m.vs_typical >= 1.5 ? `平时的 ${m.vs_typical} 倍` : `+${compact(m.rate)}/小时`}</span>
        </div>)}
      </section>

      <section className="panel insight-block">
        <h2><GitMerge size={18}/>跨平台共振</h2>
        <p className="muted">同一件事同时出现在两个以上平台，通常比单个平台的热度更可靠。</p>
        {!data.resonance.topics.length && !data.resonance.entities.length && <p className="block-empty">暂时没有跨平台出现的话题。</p>}
        {data.resonance.topics.map(t => <div className="trend-row" key={t.title}>
          <div className="trend-main">
            {t.lead_event_id ? <button className="link-button strong" onClick={() => onOpen(t.lead_event_id!)}>{t.title}</button> : <strong>{t.title}</strong>}
            <span className="trend-meta">{t.platforms.map(name).join(' · ')} · {t.event_count} 条线索 · 来自今日简报</span>
          </div>
          <span className="trend-badge">{t.platforms.length} 个平台</span>
        </div>)}
        {data.resonance.entities.length > 0 && <div className="entity-chips">{data.resonance.entities.map(e => <button key={e.key} className="entity-chip" onClick={() => onEntity(e.name)}><b>{e.name}</b>{e.platforms.length} 个平台 · {e.count} 条</button>)}</div>}
      </section>

      <section className="panel insight-block">
        <h2><Clock size={18}/>长线话题</h2>
        <p className="muted">连续多天出现在榜单上，不是一阵风，适合做更深入的内容。</p>
        {!data.long_running.length ? <p className="block-empty">{short ? `数据积累中：目前只有 ${data.history_days} 天数据，至少需要 2 天才能判断。` : '最近没有连续多天在榜的线索。'}</p> : data.long_running.map(l => <div className="trend-row" key={l.id}>
          <div className="trend-main">
            <button className="link-button strong" onClick={() => onOpen(l.id)}>{l.title}</button>
            <span className="trend-meta">{l.platforms.map(name).join(' / ')} · 首次发现 {stamp(l.first_seen_at)}</span>
          </div>
          <span className="trend-badge">在榜 {l.days} 天</span>
        </div>)}
      </section>

      <section className="panel insight-block wide">
        <h2><ListChecks size={18}/>我的选题进度</h2>
        <p className="muted">从收藏到制作，每一步卡在哪里一目了然；点标题继续处理。</p>
        <div className="pipeline">{data.pipeline.map((stage, i) => <div className="stage" key={stage.key}>
          <div className="stage-head"><span>{stage.label}</span><strong>{stage.count}</strong>{i < data.pipeline.length - 1 && <ArrowRight size={14} className="stage-arrow"/>}</div>
          {stage.events.length ? <ul>{stage.events.map(e => <li key={e.id}><button className="link-button" onClick={() => onOpen(e.id)}>{e.title}</button></li>)}</ul> : <p className="block-empty">暂无</p>}
        </div>)}</div>
      </section>
    </div>}
    {data && <p className="status-line">系统状态：来源 {data.status.sources_healthy}/{data.status.sources_enabled} 正常 · 最近扫描 {stamp(data.status.last_scan_at)} · 最近简报 {stamp(data.status.last_brief_at)} · 近 24 小时失败任务 {data.status.failed_tasks_24h} 个 · 统计范围内线索 {data.status.events_in_window} 条（已 AI 加工 {data.status.digested} 条）</p>}
  </>
}
