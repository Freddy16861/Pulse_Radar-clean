import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { CircleAlert, CircleCheck, CirclePause } from 'lucide-react'

type DashboardData = {
  days: number; timezone: string; start: string; platforms: string[]
  daily: { date: string; counts: Record<string, number> }[]
  totals: { new_events: number; new_signals: number; cross_platform: number; researched: number; ideated: number; produced: number }
  sources: { id: string; name: string; platform: string; enabled: boolean; success: number; failed: number; cancelled: number; avg_duration_ms: number | null; last_success_at: string | null; last_error: string | null; consecutive_failures: number }[]
  tasks: { task_type: string; counts: Record<string, number> }[]
}

// Platforms fold into four groups so the stack stays within validated categorical slots 1–4;
// color follows the group entity, never its rank. Per-platform detail lives in the tooltip and table.
const groups = [
  { key: 'dev', label: '开发者社区', color: '#2a78d6', platforms: ['github', 'hackernews', 'huggingface', 'v2ex'] },
  { key: 'video', label: '视频平台', color: '#eb6834', platforms: ['bilibili', 'youtube'] },
  { key: 'social', label: '社区热榜', color: '#1baf7a', platforms: ['zhihu'] },
  { key: 'blog', label: '官方博客', color: '#eda100', platforms: ['rss'] },
]
const platformColors: Record<string, string> = Object.fromEntries(groups.flatMap(g => g.platforms.map(p => [p, g.color])))
const platformNames: Record<string, string> = { github: 'GitHub', hackernews: 'Hacker News', huggingface: 'Hugging Face', v2ex: 'V2EX', bilibili: 'B站', youtube: 'YouTube', zhihu: '知乎', rss: 'RSS' }
const funnelSteps = ['#86b6ef', '#5598e7', '#2a78d6', '#1c5cab']
const status = { good: '#0ca30c', warning: '#fab219', critical: '#d03b3b', neutral: '#b4b2a9', active: '#888780' }
const taskNames: Record<string, string> = { scan: '来源扫描', event_research: '事件研究', idea_studio: '视频选题' }
const taskGroups = [
  { key: 'succeeded', label: '成功', color: status.good, statuses: ['succeeded'] },
  { key: 'partial', label: '部分成功', color: status.warning, statuses: ['partial'] },
  { key: 'failed', label: '失败/中断', color: status.critical, statuses: ['failed', 'interrupted'] },
  { key: 'cancelled', label: '已取消', color: status.neutral, statuses: ['cancelled'] },
  { key: 'active', label: '进行中', color: status.active, statuses: ['queued', 'running', 'cancelling', 'retry_wait'] },
]
const ranges = [7, 14, 30]

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    if (!ref.current) return
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)))
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

// Four integer gridline steps of 1/2/2.5/5 × 10^n that cover the peak.
function niceMax(value: number) {
  if (value <= 4) return 4
  const raw = value / 4
  const power = Math.pow(10, Math.floor(Math.log10(raw)))
  return [1, 2, 2.5, 5, 10].map(m => m * power).find(m => Number.isInteger(m) && m >= raw)! * 4
}

function DailyChart({ data }: { data: DashboardData }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const platforms = data.platforms
  const shown = groups.filter(g => g.platforms.some(p => platforms.includes(p)))
  const groupSum = (counts: Record<string, number>, g: typeof groups[number]) => g.platforms.reduce((sum, p) => sum + (counts[p] || 0), 0)
  const totals = data.daily.map(d => platforms.reduce((sum, p) => sum + (d.counts[p] || 0), 0))
  const max = niceMax(Math.max(0, ...totals))
  const height = 240, top = 22, bottom = 28, left = 34
  const plotHeight = height - top - bottom
  const band = width > left ? (width - left) / data.daily.length : 0
  const barWidth = Math.min(24, band * 0.62)
  const y = (v: number) => top + plotHeight - (v / max) * plotHeight
  const labelEvery = Math.max(1, Math.ceil(48 / Math.max(band, 1)))
  const peak = totals.indexOf(Math.max(...totals))
  const fmtDay = (day: string) => day.slice(5).replace('-', '/')
  return <div className="dash-chart" ref={ref} onPointerLeave={() => setHover(null)}>
    {width > 0 && <svg width={width} height={height} role="img" aria-label={`近 ${data.days} 天每日新信号，按平台堆叠`}>
      {[0, 1, 2, 3, 4].map(i => { const v = max / 4 * i; return <g key={i}><line x1={left} x2={width} y1={y(v)} y2={y(v)} stroke={i ? '#edf1f4' : '#d5dde4'} strokeWidth={1}/><text x={left - 8} y={y(v) + 4} textAnchor="end" className="dash-axis">{Math.round(v)}</text></g> })}
      {data.daily.map((day, i) => {
        const cx = left + band * i + band / 2
        let base = 0
        const present = shown.filter(g => groupSum(day.counts, g))
        return <g key={day.date}>
          {present.map((g, j) => {
            const value = groupSum(day.counts, g)
            const y0 = y(base), y1 = y(base + value)
            base += value
            // 2px surface gap between stacked segments; only the top segment gets the rounded data-end.
            const gapTop = j < present.length - 1 ? 1 : 0, gapBottom = j > 0 ? 1 : 0
            const h = Math.max(0, y0 - y1 - gapTop - gapBottom), x = cx - barWidth / 2, yy = y1 + gapTop
            const r = j === present.length - 1 ? Math.min(4, h) : 0
            return <path key={g.key} fill={g.color} opacity={hover === null || hover === i ? 1 : .45}
              d={`M${x},${yy + h} V${yy + r} Q${x},${yy} ${x + r},${yy} H${x + barWidth - r} Q${x + barWidth},${yy} ${x + barWidth},${yy + r} V${yy + h} Z`}/>
          })}
          {i === peak && totals[i] > 0 && <text x={cx} y={y(totals[i]) - 7} textAnchor="middle" className="dash-value">{totals[i]}</text>}
          {i % labelEvery === (data.daily.length - 1) % labelEvery && <text x={cx} y={height - 8} textAnchor="middle" className="dash-axis">{fmtDay(day.date)}</text>}
          <rect x={left + band * i} y={top} width={band} height={plotHeight} fill="transparent" tabIndex={0} aria-label={`${day.date} 新信号 ${totals[i]}`}
            onPointerEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}/>
        </g>
      })}
    </svg>}
    {hover !== null && width > 0 && <div className="dash-tooltip" style={left + band * hover + band / 2 > width / 2 ? { right: width - (left + band * hover + band / 2 - barWidth / 2 - 10), top } : { left: left + band * hover + band / 2 + barWidth / 2 + 10, top }}>
      <div className="dash-tooltip-title">{data.daily[hover].date}</div>
      <div className="dash-tooltip-row"><strong>{totals[hover]}</strong><span>合计</span></div>
      {shown.map(g => { const counts = data.daily[hover].counts; const detail = g.platforms.filter(p => platforms.includes(p) && counts[p]).map(p => `${platformNames[p] || p} ${counts[p]}`).join(' · ')
        return <div className="dash-tooltip-row" key={g.key}><i style={{ background: g.color }}/><strong>{groupSum(counts, g)}</strong><span>{g.label}{detail && <small> {detail}</small>}</span></div> })}
    </div>}
  </div>
}

function Funnel({ totals }: { totals: DashboardData['totals'] }) {
  const stages = [['发现事件', totals.new_events], ['已研究', totals.researched], ['已出选题', totals.ideated], ['已制作', totals.produced]] as const
  const first = Math.max(stages[0][1], 1)
  return <div className="dash-bars">{stages.map(([label, value], i) => <div className="dash-bar-row" key={label}>
    <span className="dash-bar-label">{label}</span>
    <div className="dash-bar-track"><div className="dash-bar" style={{ width: `${(value / first) * 100}%`, minWidth: value ? 2 : 0, background: funnelSteps[i] }}/><span className="dash-bar-value">{value}{i > 0 && <small>{Math.round(value / first * 100)}%</small>}</span></div>
  </div>)}</div>
}

function StackedRow({ parts }: { parts: { label: string; value: number; color: string }[] }) {
  const total = parts.reduce((sum, p) => sum + p.value, 0)
  if (!total) return <div className="dash-stack empty-stack"/>
  return <div className="dash-stack">{parts.filter(p => p.value).map(p => <div key={p.label} title={`${p.label} ${p.value}`} style={{ flexGrow: p.value, background: p.color }}/>)}</div>
}

export function Dashboard({ stamp }: { stamp: (date: string | null) => string }) {
  const [days, setDays] = useState(14)
  const [data, setData] = useState<DashboardData | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    const load = () => fetch(`/api/dashboard?days=${days}`, { signal: controller.signal })
      .then(r => r.ok ? r.json() : Promise.reject(new Error('看板数据读取失败')))
      .then(d => { setData(d); setError('') })
      .catch(e => { if (e.name !== 'AbortError') setError(e.message) })
    void load()
    const timer = window.setInterval(load, 30000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [days])
  const totals = data?.totals
  const runs = data?.sources.reduce((acc, s) => ({ ok: acc.ok + s.success, all: acc.all + s.success + s.failed }), { ok: 0, all: 0 })
  return <>
    <div className="page-title"><div><div className="eyebrow">DASHBOARD</div><h1>一眼看清，雷达在发现什么。</h1><p className="muted">按本地日期（{data?.timezone || '…'}）统计；采集时间不等于原文发布时间。</p></div>
      <div className="chips" role="group" aria-label="统计范围">{ranges.map(r => <button key={r} className={days === r ? 'chip selected' : 'chip'} aria-pressed={days === r} onClick={() => setDays(r)}>近 {r} 天</button>)}</div></div>
    {error && <div className="alert" role="alert"><CircleAlert size={18}/>{error}</div>}
    {!data || !totals ? <div className="empty">正在读取看板数据…</div> : <>
      <div className="dash-stats">
        <div><span>新增事件</span><strong>{totals.new_events}</strong></div>
        <div><span>新信号</span><strong>{totals.new_signals}</strong></div>
        <div><span>跨平台事件</span><strong>{totals.cross_platform}</strong></div>
        <div><span>已研究事件</span><strong>{totals.researched}</strong></div>
        <div><span>采集成功率</span><strong>{runs && runs.all ? `${Math.round(runs.ok / runs.all * 100)}%` : '—'}</strong></div>
      </div>
      <div className="dash-grid">
        <section className="panel dash-wide"><div className="section-heading"><div><h2>每日新信号</h2><p className="muted">首次进入榜单或订阅源的条目，按平台类型堆叠</p></div>
          <div className="dash-legend">{groups.filter(g => g.platforms.some(p => data.platforms.includes(p))).map(g => <span key={g.key} title={g.platforms.map(p => platformNames[p] || p).join('、')}><i style={{ background: g.color }}/>{g.label}</span>)}</div></div>
          <DailyChart data={data}/>
          <details className="dash-table"><summary>查看数据表</summary><table><thead><tr><th>日期</th>{data.platforms.map(p => <th key={p}>{platformNames[p] || p}</th>)}<th>合计</th></tr></thead>
            <tbody>{data.daily.map(d => <tr key={d.date}><td>{d.date}</td>{data.platforms.map(p => <td key={p}>{d.counts[p] || 0}</td>)}<td>{data.platforms.reduce((s, p) => s + (d.counts[p] || 0), 0)}</td></tr>)}</tbody></table></details>
        </section>
        <section className="panel"><h2>选题转化</h2><p className="muted">范围内新发现的事件走到了哪一步</p><Funnel totals={totals}/></section>
        <section className="panel"><h2>来源健康</h2><p className="muted">范围内每次实际采集的结果</p>
          <div className="dash-legend compact"><span><i style={{ background: status.good }}/>成功</span><span><i style={{ background: status.critical }}/>失败</span><span><i style={{ background: status.neutral }}/>取消</span></div>
          {data.sources.map(s => { const health = !s.enabled ? ['已停用', CirclePause, 'off'] as const : s.last_error ? ['异常', CircleAlert, 'bad'] as const : ['正常', CircleCheck, 'good'] as const
            return <div className="dash-source" key={s.id}>
              <div className="dash-source-head"><strong><i style={{ background: platformColors[s.platform] }}/>{s.name}</strong><span className={`dash-health ${health[2]}`}>{(() => { const Icon = health[1]; return <Icon size={13}/> })()}{health[0]}</span></div>
              <StackedRow parts={[{ label: '成功', value: s.success, color: status.good }, { label: '失败', value: s.failed, color: status.critical }, { label: '取消', value: s.cancelled, color: status.neutral }]}/>
              <small>成功 {s.success} · 失败 {s.failed}{s.cancelled ? ` · 取消 ${s.cancelled}` : ''} · 平均耗时 {s.avg_duration_ms === null ? '—' : `${(s.avg_duration_ms / 1000).toFixed(1)} 秒`} · 最近成功 {stamp(s.last_success_at)}</small>
            </div> })}
        </section>
        <section className="panel dash-wide"><h2>任务结果</h2><p className="muted">范围内创建的任务，按类型与状态</p>
          <div className="dash-legend compact">{taskGroups.map(g => <span key={g.key}><i style={{ background: g.color }}/>{g.label}</span>)}</div>
          {!data.tasks.length ? <p className="muted">这个范围内还没有任务。</p> : data.tasks.map(t => {
            const parts = taskGroups.map(g => ({ label: g.label, color: g.color, value: g.statuses.reduce((sum, st) => sum + (t.counts[st] || 0), 0) }))
            return <div className="dash-task" key={t.task_type}><span className="dash-bar-label">{taskNames[t.task_type] || t.task_type}</span><StackedRow parts={parts}/>
              <small>{parts.filter(p => p.value).map(p => `${p.label} ${p.value}`).join(' · ')}</small></div> })}
        </section>
      </div>
    </>}
  </>
}
