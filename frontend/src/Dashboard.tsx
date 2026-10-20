import { Fragment, useEffect, useId, useMemo, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from 'react'
import * as echarts from 'echarts/core'
import { BarChart, EffectScatterChart, FunnelChart, HeatmapChart, LineChart, PieChart, ScatterChart } from 'echarts/charts'
import { GridComponent, LegendComponent, MarkAreaComponent, TitleComponent, TooltipComponent, VisualMapComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsOption } from 'echarts'

// Only the chart types and components this board uses are bundled.
echarts.use([BarChart, EffectScatterChart, FunnelChart, HeatmapChart, LineChart, PieChart, ScatterChart,
  GridComponent, LegendComponent, MarkAreaComponent, TitleComponent, TooltipComponent, VisualMapComponent, CanvasRenderer])

type Item = { id: string; title: string; category: string | null }
type Rising = { key: string; name: string; count: number; baseline: number | null; ratio: number | null; is_new: boolean; platforms: string[]; events: Item[]; daily: number[] }
type Momentum = Item & { platform: string; unit: string; value: number; delta: number; hours: number; rate: number; vs_typical: number }
type Lasting = Item & { days: number; platforms: string[]; first_seen_at: string; presence: number[] }
type Hot = Item & { heat: number; heat_prev: number; trend: string; trend_pct: number | null; sources: number; platforms: string[]; reports: number }
type Stage = { key: string; label: string; count: number; events: Item[] }
type Latest = Item & { platforms: string[]; first_seen_at: string }
type Volume = { platform: string; counts: number[]; total: number }
type Insights = {
  ref_day: number | null; history_days: number; data_days: number[]; day_labels: string[]; entities_ready: boolean
  rising: Rising[]; momentum: Momentum[]; long_running: Lasting[]; pipeline: Stage[]; hot: Hot[]
  volume: Volume[]; daily_events: number[]; latest: Latest[]
  resonance: { topics: { title: string; platforms: string[]; lead_event_id: string | null; event_count: number }[]; entities: { key: string; name: string; platforms: string[]; count: number }[]
    matrix: { platforms: string[]; rows: { key: string; name: string; counts: number[] }[] } }
  status: { sources_enabled: number; sources_healthy: number; last_scan_at: string | null; last_brief_at: string | null; failed_tasks_24h: number; events_in_window: number; events_prev_window: number; collected_in_window: number; digested: number; filtered_out: number; min_relevance: number }
}
type Props = { stamp: (date: string | null) => string; platforms: Record<string, string>; onOpen: (eventId: string) => void; onEntity: (name: string) => void }
type ChartClick = { seriesIndex?: number; dataIndex: number; data?: unknown }

// A platform keeps its color wherever it appears, so filtering never repaints anything.
const PLATFORM_COLORS: Record<string, string> = {
  hackernews: '#3d7cc9', github: '#e07a3f', huggingface: '#c99a1e', x: '#2f9e8a', bilibili: '#d9577f', weibo: '#c8463a', zhihu: '#5b6fd6',
  youtube: '#a23b72', v2ex: '#6b8e23', douyin: '#7b61c9', toutiao: '#b5651d', juejin: '#1f9fbf', reddit: '#8f5a3c', rss: '#7a8796', web: '#5f7f8c',
}
const OTHER = '#c3ccd5'
const colorOf = (p: string) => PLATFORM_COLORS[p] || OTHER
const TREND: Record<string, string> = { rising: '#c8463a', new: '#2f9e8a', flat: '#98a4b1' }
const TREND_NAME: Record<string, string> = { rising: '上升', new: '新出现', flat: '平稳' }
const trendOf = (t: string) => t === 'rising' || t === 'new' ? t : 'flat'
const AX = '#98a4b1', GRID = '#eef1f4', T1 = '#1d2b38', T2 = '#475767'
const MONO = 'ui-monospace, "Cascadia Code", Consolas, monospace'
const MAX_SERIES = 8
const ranges = [7, 14, 30]
const compact = (n: number) => n >= 1e8 ? `${(n / 1e8).toFixed(1)}亿` : n >= 1e4 ? `${(n / 1e4).toFixed(1)}万` : Math.round(n).toLocaleString('zh-CN')
const alpha = (hex: string, a: number) => hex + Math.round(a * 255).toString(16).padStart(2, '0')
const vgrad = (c: string, a1: number, a2: number) => new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: alpha(c, a1) }, { offset: 1, color: alpha(c, a2) }])
// Tooltip formatters return HTML; titles come from scraped pages and must never be rendered as markup.
const esc = (s: string) => s.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!)
const tooltip = { backgroundColor: '#fff', borderColor: '#cfd7df', textStyle: { color: T1, fontSize: 12 }, extraCssText: 'box-shadow:0 6px 20px rgba(29,43,56,.08);border-radius:8px;max-width:280px;white-space:normal' }
const axisLabel = { color: AX, fontFamily: MONO, fontSize: 10 }

function EChart({ option, onClick, label }: { option: EChartsOption; onClick?: (p: ChartClick) => void; label: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const chart = useRef<ReturnType<typeof echarts.init> | null>(null)
  useEffect(() => {
    const c = echarts.init(ref.current!)
    chart.current = c
    const ro = new ResizeObserver(() => c.resize())
    ro.observe(ref.current!)
    return () => { ro.disconnect(); c.dispose(); chart.current = null }
  }, [])
  useEffect(() => { chart.current?.setOption(option, true) }, [option])
  useEffect(() => {
    const c = chart.current
    if (!c || !onClick) return
    const handler = (p: unknown) => onClick(p as ChartClick)
    c.on('click', handler)
    return () => { c.off('click', handler) }
  }, [onClick])
  return <div ref={ref} className="chart" role="img" aria-label={label}/>
}

function Spark({ values, color }: { values: number[]; color: string }) {
  const id = useId()
  if (values.length < 2) return null
  const w = 62, h = 28, mx = Math.max(...values), mn = Math.min(...values)
  const pts = values.map((v, i) => [2 + i * (w - 6) / (values.length - 1), h - 4 - (v - mn) / (mx - mn || 1) * (h - 10)])
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(' ')
  const last = pts[pts.length - 1]
  return <svg viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
    <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={color} stopOpacity=".25"/><stop offset="1" stopColor={color} stopOpacity="0"/></linearGradient></defs>
    <path d={`${d} L${last[0]} ${h} L2 ${h}Z`} fill={`url(#${id})`}/><path d={d} fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round"/><circle cx={last[0]} cy={last[1]} r="2.4" fill={color}/>
  </svg>
}

function Kpi({ label, value, unit, sub, tone, color, spark }: { label: string; value: string | number; unit?: string; sub: string; tone?: string; color: string; spark?: number[] }) {
  return <div className="dash-kpi" style={{ '--k': color } as CSSProperties}>
    <span>{label}</span><strong>{value}{unit && <small>{unit}</small>}</strong>{spark && <Spark values={spark} color={color}/>}<em className={tone}>{sub}</em>
  </div>
}

type Blip = { h: Hot; a: number; r: number; lit: number; x: number; y: number }

// Radar scope: one sector per platform; stories sit closer to the center the higher they rank by heat (the list arrives sorted).
function Radar({ hot, sectors, names, sel, onOpen }: { hot: Hot[]; sectors: string[]; names: Record<string, string>; sel: string | null; onOpen: (id: string) => void }) {
  const wrap = useRef<HTMLDivElement>(null), canvas = useRef<HTMLCanvasElement>(null)
  const blips = useRef<Blip[]>([]), sweep = useRef(-Math.PI / 2)
  const [tip, setTip] = useState<Blip | null>(null)
  useEffect(() => {
    const el = wrap.current!, cv = canvas.current!, ctx = cv.getContext('2d')!
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches
    const span = 2 * Math.PI / Math.max(1, sectors.length)
    const sectorA = (i: number) => -Math.PI / 2 + i * span
    blips.current = hot.flatMap((h, k) => {
      const si = sectors.findIndex(s => h.platforms.includes(s))
      return si < 0 ? [] : [{ h, a: sectorA(si) + span * (0.2 + (k * 0.37) % 0.6), r: 0.12 + k / Math.max(1, hot.length - 1) * 0.8, lit: reduce ? 1 : 0, x: 0, y: 0 }]
    })
    let W = 0, H = 0, R = 0, cx = 0, cy = 0, raf = 0
    const resize = () => {
      const b = el.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1)
      W = b.width; H = b.height; cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      R = Math.max(10, Math.min(W, H) / 2 - 24); cx = W / 2; cy = H / 2
    }
    const draw = () => {
      ctx.clearRect(0, 0, W, H)
      ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.fillStyle = '#f8fbfa'; ctx.fill()
      for (let i = 1; i <= 4; i++) { ctx.beginPath(); ctx.arc(cx, cy, R * i / 4, 0, Math.PI * 2); ctx.strokeStyle = i === 4 ? 'rgba(47,122,115,.35)' : 'rgba(47,122,115,.14)'; ctx.lineWidth = 1; ctx.stroke() }
      sectors.forEach((p, i) => {
        const a = sectorA(i), m = a + span / 2
        ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R); ctx.strokeStyle = 'rgba(47,122,115,.14)'; ctx.stroke()
        if (sel === p) { ctx.beginPath(); ctx.moveTo(cx, cy); ctx.arc(cx, cy, R, a, a + span); ctx.closePath(); ctx.fillStyle = alpha(colorOf(p), .08); ctx.fill() }
        ctx.font = '600 11px Inter, "Noto Sans SC", sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
        ctx.fillStyle = !sel || sel === p ? colorOf(p) : '#cfd7df'; ctx.fillText(names[p] || p, cx + Math.cos(m) * (R + 13), cy + Math.sin(m) * (R + 13))
      })
      ctx.textBaseline = 'alphabetic'
      const s = sweep.current
      if (!reduce && 'createConicGradient' in ctx) {
        const g = ctx.createConicGradient(s - 0.9, cx, cy)
        g.addColorStop(0, 'rgba(47,158,138,0)'); g.addColorStop(0.9 / (Math.PI * 2), 'rgba(47,158,138,.22)'); g.addColorStop(0.9 / (Math.PI * 2) + 0.001, 'rgba(47,158,138,0)')
        ctx.beginPath(); ctx.moveTo(cx, cy); ctx.arc(cx, cy, R, s - 0.9, s); ctx.closePath(); ctx.fillStyle = g; ctx.fill()
        ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + Math.cos(s) * R, cy + Math.sin(s) * R); ctx.strokeStyle = 'rgba(47,122,115,.7)'; ctx.lineWidth = 1.5; ctx.stroke(); ctx.lineWidth = 1
      }
      blips.current.forEach(b => {
        const d = ((s - b.a) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2)
        if (d < 0.08) b.lit = 1
        if (!reduce) b.lit = Math.max(0.45, b.lit * 0.992)
        b.x = cx + Math.cos(b.a) * b.r * R; b.y = cy + Math.sin(b.a) * b.r * R
        const c = TREND[trendOf(b.h.trend)], sz = 3 + Math.min(b.h.reports, 6) * 1.1
        ctx.globalAlpha = (!sel || b.h.platforms.includes(sel) ? 1 : 0.15) * b.lit
        ctx.beginPath(); ctx.arc(b.x, b.y, sz + 6 * b.lit, 0, Math.PI * 2); ctx.fillStyle = alpha(c, .15); ctx.fill()
        ctx.beginPath(); ctx.arc(b.x, b.y, sz, 0, Math.PI * 2); ctx.fillStyle = c; ctx.fill()
        ctx.globalAlpha = 1
      })
      ctx.beginPath(); ctx.arc(cx, cy, 3, 0, Math.PI * 2); ctx.fillStyle = '#2f7a73'; ctx.fill()
    }
    const loop = () => { sweep.current += 0.012; draw(); raf = requestAnimationFrame(loop) }
    const ro = new ResizeObserver(() => { resize(); if (reduce) draw() })
    ro.observe(el); resize()
    if (reduce) draw(); else loop()
    return () => { ro.disconnect(); cancelAnimationFrame(raf) }
  }, [hot, sectors, names, sel])
  const hit = (e: MouseEvent) => {
    const b = wrap.current!.getBoundingClientRect(), x = e.clientX - b.left, y = e.clientY - b.top
    return blips.current.find(p => Math.hypot(p.x - x, p.y - y) < 10 && (!sel || p.h.platforms.includes(sel))) || null
  }
  return <div className="scope" ref={wrap} onMouseMove={e => setTip(hit(e))} onMouseLeave={() => setTip(null)} onClick={e => { const b = hit(e); if (b) onOpen(b.h.id) }}>
    <canvas ref={canvas} role="img" aria-label="热点雷达：按平台分扇区、按热度分圈层的事件分布"/>
    {tip && <div className="scope-tip" style={{ left: tip.x, top: tip.y }}>{tip.h.title}<small>热度 {tip.h.heat.toFixed(1)} · {tip.h.sources} 个来源 · {TREND_NAME[trendOf(tip.h.trend)]}</small></div>}
  </div>
}

function Card({ span, title, note, extra, children }: { span: number; title: string; note?: string; extra?: ReactNode; children: ReactNode }) {
  return <section className={`dash-card span-${span}`}><div className="card-head"><h2>{title}</h2>{extra || (note && <small>{note}</small>)}</div>{children}</section>
}

export function Dashboard({ stamp, platforms, onOpen, onEntity }: Props) {
  const [days, setDays] = useState(7)
  const [data, setData] = useState<Insights | null>(null)
  const [error, setError] = useState('')
  const [sel, setSel] = useState<string | null>(null)
  const [stage, setStage] = useState<string | null>(null)
  const [tab, setTab] = useState<'hot' | 'momentum'>('hot')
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
  const touches = (ps: string[]) => !sel || ps.includes(sel)
  const toggle = (p: string) => setSel(s => s === p ? null : p)

  // Volume: the largest platforms get their own series; the long tail folds into "其他" unless it is the one being filtered.
  const volume = useMemo(() => {
    if (!data) return null
    const shown = data.volume.filter((v, i) => i < MAX_SERIES || v.platform === sel)
    const rest = data.volume.filter(v => !shown.includes(v))
    const other = rest.length ? { platform: '', counts: data.day_labels.map((_, d) => rest.reduce((s, v) => s + v.counts[d], 0)), total: rest.reduce((s, v) => s + v.total, 0) } : null
    return other ? [...shown, other] : shown
  }, [data, sel])

  const volOption = useMemo<EChartsOption | null>(() => !data || !volume?.length ? null : {
    tooltip: { ...tooltip, trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: '#2f7a73', opacity: .4 } } },
    grid: { left: 4, right: 12, top: 12, bottom: 4, containLabel: true },
    xAxis: { type: 'category', boundaryGap: false, data: data.day_labels, axisLine: { lineStyle: { color: '#e2e7ec' } }, axisTick: { show: false }, axisLabel },
    yAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: GRID } }, axisLabel },
    series: volume.map((v, i) => {
      const c = v.platform ? colorOf(v.platform) : OTHER, lit = !sel || sel === v.platform
      return { name: v.platform ? name(v.platform) : '其他', type: 'line', stack: 'v', smooth: .35, symbol: 'none', data: v.counts,
        lineStyle: { width: 1.5, color: c, opacity: lit ? 1 : .15 }, itemStyle: { color: c }, areaStyle: { color: vgrad(c, lit ? .32 : .04, lit ? .04 : 0) }, emphasis: { focus: 'series' },
        ...(i === 0 && data.day_labels.length > 2 ? { markArea: { silent: true, itemStyle: { color: 'rgba(47,122,115,.06)' }, label: { color: '#2f7a73', fontSize: 10 },
          data: [[{ name: '最近 24 小时', xAxis: data.day_labels[data.day_labels.length - 2] }, { xAxis: data.day_labels[data.day_labels.length - 1] }]] } } : {}) }
    }),
  }, [data, volume, sel])

  const rising = useMemo(() => data ? [...data.rising.slice(0, 7)].reverse() : [], [data])
  const riseOption = useMemo<EChartsOption | null>(() => !rising.length ? null : {
    tooltip: { ...tooltip, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(47,122,115,.05)' } },
      formatter: (ps: unknown) => { const r = rising[(ps as ChartClick[])[0].dataIndex]
        return `<b>${esc(r.name)}</b><br>今天 ${r.count} 条线索${r.baseline != null ? ` · 之前日均 ${r.baseline}` : ''}<br>${esc(r.platforms.map(name).join(' / '))}<br><span style="color:${AX}">点击查看相关线索</span>` } },
    grid: { left: 8, right: 56, top: 4, bottom: 4, containLabel: true },
    xAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: GRID } }, axisLabel },
    yAxis: { type: 'category', data: rising.map(r => r.name), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: T1, fontSize: 12, width: 80, overflow: 'truncate' } },
    series: [
      { type: 'bar', barWidth: 10, cursor: 'pointer', data: rising.map(r => { const c = r.is_new ? TREND.new : r.ratio && r.ratio >= 2 ? TREND.rising : '#c26b2c'
          return { value: r.count, itemStyle: { opacity: touches(r.platforms) ? 1 : .18, borderRadius: [0, 5, 5, 0], color: new echarts.graphic.LinearGradient(0, 0, 1, 0, [{ offset: 0, color: alpha(c, .2) }, { offset: 1, color: c }]) } } }),
        label: { show: true, position: 'right', fontFamily: MONO, fontSize: 11, formatter: (p: unknown) => { const r = rising[(p as ChartClick).dataIndex]; return r.is_new ? '{n|新}' : r.ratio ? `{x|${r.ratio}×}` : `{x|${r.count}}` },
          rich: { n: { color: TREND.new, fontWeight: 600 }, x: { color: T2 } } } },
      { type: 'scatter', symbol: 'rect', symbolSize: [2, 16], z: 5, silent: true, tooltip: { show: false },
        data: rising.map(r => ({ value: r.baseline ?? '-', itemStyle: { color: T1, opacity: touches(r.platforms) ? .7 : .12 } })) },
    ],
  }, [rising, sel])

  const hotOption = useMemo<EChartsOption | null>(() => !data?.hot.length ? null : {
    tooltip: { ...tooltip, formatter: (p: unknown) => { const h = ((p as ChartClick).data as { h: Hot }).h
      return `<b>${esc(h.title)}</b><br>热度 ${h.heat.toFixed(1)} · ${h.sources} 个独立来源${h.reports > 1 ? ` · 合并 ${h.reports} 条` : ''}<br>${esc(h.platforms.map(name).join(' / '))}` } },
    legend: { top: 0, right: 0, icon: 'circle', itemWidth: 7, itemHeight: 7, itemGap: 8, textStyle: { color: T2, fontSize: 11 } },
    grid: { left: 30, right: 14, top: 26, bottom: 34 },
    xAxis: { type: 'value', minInterval: 1, name: '独立来源数', nameLocation: 'middle', nameGap: 20, nameTextStyle: { color: AX, fontSize: 11 }, splitLine: { lineStyle: { color: GRID } }, axisLabel,
      min: v => Math.max(0, v.min - 1), max: v => v.max + 1 },
    yAxis: { type: 'value', min: 0, splitLine: { lineStyle: { color: GRID } }, axisLabel },
    series: ['rising', 'new', 'flat'].map(t => ({
      name: TREND_NAME[t], type: t === 'flat' ? 'scatter' : 'effectScatter', cursor: 'pointer',
      rippleEffect: { scale: 2.4, brushType: 'stroke', period: 3.2 }, itemStyle: { color: TREND[t] },
      symbolSize: (v: number[]) => 7 + Math.min(v[2], 8) * 4,
      data: data.hot.filter(h => trendOf(h.trend) === t).map(h => ({ value: [h.sources, +h.heat.toFixed(2), h.reports], h,
        itemStyle: { color: alpha(TREND[t], .7), borderColor: TREND[t], borderWidth: 1, opacity: touches(h.platforms) ? 1 : .15 } })),
    })) as EChartsOption['series'],
  }, [data, sel])

  const shareOption = useMemo<EChartsOption | null>(() => !data?.volume.length ? null : {
    tooltip: { ...tooltip, formatter: (p: unknown) => { const q = p as { name: string; value: number; percent: number }; return `${esc(q.name)}：${q.value} 条 · ${q.percent}%` } },
    legend: { bottom: 0, type: 'scroll', icon: 'circle', itemWidth: 7, itemHeight: 7, itemGap: 10, textStyle: { color: T2, fontSize: 11 } },
    title: { text: String(data!.status.events_in_window), subtext: '条线索', left: 'center', top: '33%', textStyle: { color: T1, fontSize: 22, fontWeight: 700 }, subtextStyle: { color: AX, fontSize: 11 }, itemGap: 2 },
    series: [{ type: 'pie', roseType: 'radius', radius: ['32%', '70%'], center: ['50%', '44%'], cursor: 'pointer', itemStyle: { borderColor: '#fff', borderWidth: 2, borderRadius: 4 }, label: { show: false },
      data: data.volume.map(v => ({ name: name(v.platform), value: v.total, platform: v.platform, itemStyle: { color: colorOf(v.platform), opacity: !sel || sel === v.platform ? 1 : .18 } })) }],
  }, [data, sel])

  // Keep the platforms where these names are talked about most, so the columns stay readable in a third of the row.
  const matrix = useMemo(() => {
    const m = data?.resonance.matrix
    if (!m) return null
    const cols = m.platforms.map((p, i) => ({ p, i, n: m.rows.reduce((s, r) => s + r.counts[i], 0) })).sort((a, b) => b.n - a.n).slice(0, 6).sort((a, b) => a.i - b.i)
    return { platforms: cols.map(c => c.p), rows: m.rows.map(r => ({ ...r, counts: cols.map(c => r.counts[c.i]) })) }
  }, [data])
  const resOption = useMemo<EChartsOption | null>(() => !matrix?.rows.length ? null : {
    tooltip: { ...tooltip, formatter: (p: unknown) => { const v = (p as { value: number[] }).value; return `${esc(matrix.rows[v[1]].name)} · ${esc(name(matrix.platforms[v[0]]))}：${v[2]} 条线索` } },
    grid: { left: 8, right: 4, top: 4, bottom: 24, containLabel: true },
    xAxis: { type: 'category', data: matrix.platforms.map(name), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: T2, fontSize: 11, interval: 0, width: 56, overflow: 'truncate' } },
    yAxis: { type: 'category', inverse: true, data: matrix.rows.map(r => r.name), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: T1, fontSize: 12, width: 80, overflow: 'truncate' } },
    visualMap: { show: false, min: 0, max: Math.max(1, ...matrix.rows.flatMap(r => r.counts)), inRange: { color: ['#f4f6f8', '#cfe8e3', '#8fcbbf', '#4ea596', '#2f7a73'] } },
    series: [{ type: 'heatmap', cursor: 'pointer', label: { show: true, fontFamily: MONO, fontSize: 11, color: T1, formatter: (p: unknown) => String((p as { value: number[] }).value[2] || '') },
      itemStyle: { borderColor: '#fff', borderWidth: 3, borderRadius: 5 }, emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(47,122,115,.35)' } },
      data: matrix.rows.flatMap((r, y) => r.counts.map((v, x) => ({ value: [x, y, v], itemStyle: { opacity: !sel || sel === matrix.platforms[x] ? 1 : .2 } }))) }],
  }, [matrix, sel])

  const funnelOption = useMemo<EChartsOption | null>(() => !data ? null : {
    tooltip: { ...tooltip, formatter: (p: unknown) => { const q = p as { name: string; data: { count: number } }; return `${esc(q.name)}：${q.data.count} 条<br><span style="color:${AX}">点击查看是哪些</span>` } },
    series: [{ type: 'funnel', left: 8, right: 8, top: 6, bottom: 6, minSize: '30%', gap: 4, sort: 'none', cursor: 'pointer',
      label: { position: 'inside', color: '#fff', fontWeight: 600, fontSize: 12, formatter: (p: unknown) => { const q = p as { name: string; data: { count: number } }; return `${q.name.split('、')[0]}  ${q.data.count}` } },
      itemStyle: { borderWidth: 0 },
      // Funnel width follows the stage order, not the counts, so a stage with more items than the one before still reads as the next step.
      data: data.pipeline.map((s, i) => ({ name: s.label, value: data.pipeline.length - i, count: s.count, itemStyle: { color: vgrad(['#3d7cc9', '#2f9e8a', '#e0a526', '#7b61c9'][i % 4], 1, .78) } })) }],
  }, [data])

  if (error && !data) return <div className="alert" role="alert">{error}</div>
  if (!data) return <div className="empty">正在读取趋势数据…</div>

  const short = data.history_days < 2
  const st = data.status
  const prev = st.events_prev_window
  const pct = prev ? Math.round((st.events_in_window - prev) / prev * 100) : null
  const stageOf = (k: string) => data.pipeline.find(p => p.key === k)
  const risingDaily = data.data_days.map((_, d) => data.rising.reduce((s, r) => s + (r.daily[d] || 0), 0))
  const sectors = data.volume.map(v => v.platform).filter(p => data.hot.some(h => h.platforms.includes(p))).slice(0, 6)
  const maxHeat = Math.max(1e-9, ...data.hot.map(h => h.heat))
  const shownDays = data.day_labels.slice(-7)
  const picked = stage ? stageOf(stage) : null
  const ticker = (copy: string) => data.latest.map(e => { const p = e.platforms[0] || ''
    return <button key={e.id + copy} tabIndex={copy ? -1 : 0} onClick={() => onOpen(e.id)}><em style={{ '--c': colorOf(p) } as CSSProperties}>{name(p)}</em>{e.title}</button> })

  return <div className="dash">
    <div className="page-title"><div><div className="eyebrow">TRENDS</div><h1>趋势洞察</h1>
      <p className="muted">什么在升温、谁涨得最快、哪件事在多个平台同时出现。"今天"指最近 24 小时，已积累 {data.history_days} 天数据。</p></div>
      <div className="dash-tools">
        <span className="dash-live"><i aria-hidden="true"/>上次扫描 {stamp(st.last_scan_at)}</span>
        <div className="dash-seg" role="group" aria-label="统计范围">{ranges.map(r => <button key={r} aria-pressed={days === r} onClick={() => setDays(r)}>近 {r} 天</button>)}</div>
      </div></div>
    {error && <div className="alert" role="alert">{error}</div>}
    {!data.entities_ready && <div className="notice">公司、模型、产品名称会在下一次 AI 加工后提取出来；之前加工过的线索也会自动补提取一次。</div>}

    {data.volume.length > 0 && <div className="dash-filters" role="group" aria-label="按平台筛选"><span>平台筛选</span>
      {data.volume.map(v => <button key={v.platform} className="pchip" style={{ '--c': colorOf(v.platform) } as CSSProperties} aria-pressed={sel === v.platform} onClick={() => toggle(v.platform)}><i/>{name(v.platform)}</button>)}
      {sel && <button className="pchip" onClick={() => setSel(null)}>清除筛选</button>}</div>}

    <section className="dash-kpis" aria-label="核心指标">
      <Kpi label="科技/AI 线索" value={st.events_in_window.toLocaleString('zh-CN')} sub={pct != null ? `${pct >= 0 ? '+' : ''}${pct}% 较上期` : `已过滤 ${st.filtered_out} 条非科技/AI`} tone={pct == null ? '' : pct >= 0 ? 'up' : 'dn'} color="#2f7a73" spark={data.daily_events}/>
      <Kpi label="升温中的名称" value={data.rising.length} unit="个" sub={`${data.rising.filter(r => r.is_new).length} 个新出现`} tone="up" color="#c8463a" spark={risingDaily}/>
      <Kpi label="多源报道事件" value={data.hot.length} unit="件" sub={`${data.hot.filter(h => h.trend === 'rising').length} 件正在上升`} color="#c26b2c"/>
      <Kpi label="跨平台共振" value={data.resonance.topics.length + data.resonance.entities.length} unit="个" sub="话题 + 名称" color="#3d7cc9"/>
      <Kpi label="来源正常" value={st.sources_healthy} unit={`/${st.sources_enabled}`} sub={st.sources_healthy < st.sources_enabled ? `${st.sources_enabled - st.sources_healthy} 个来源异常` : '全部正常'} tone={st.sources_healthy < st.sources_enabled ? 'warn' : 'up'} color="#b7791f"/>
      <Kpi label="已出选题待制作" value={stageOf('idea_not_produced')?.count ?? 0} unit="条" sub={`近 7 天制作 ${stageOf('produced_week')?.count ?? 0} 条`} color="#7b61c9"/>
    </section>

    <div className="dash-grid">
      <Card span={3} title="线索量走势" note="按平台堆叠">
        {volOption ? <EChart option={volOption} label="按平台堆叠的每日线索量"/> : <p className="empty-note">扫描到线索后这里会显示每天的数量。</p>}
      </Card>
      <Card span={3} title="升温最快的名称" note={short ? '今天被多条线索提到' : '柱 = 今天 · 竖线 = 之前日均'}>
        {riseOption ? <EChart option={riseOption} label="升温最快的公司、模型、产品" onClick={p => p.seriesIndex === 0 && onEntity(rising[p.dataIndex].name)}/> : <p className="empty-note">还没有被两条以上线索同时提到的名称。</p>}
      </Card>
      <Card span={3} title="事件热度" note="气泡 = 合并报道数">
        {hotOption ? <EChart option={hotOption} label="多源报道事件的热度与来源数" onClick={p => onOpen((p.data as { h: Hot }).h.id)}/> : <p className="empty-note">最近 48 小时还没有被两个以上独立来源同时报道的事件。</p>}
      </Card>
      <Card span={3} title="平台占比" note="点扇区可筛选">
        {shareOption ? <EChart option={shareOption} label="各平台线索占比" onClick={p => { const pl = (p.data as { platform: string }).platform; if (pl) toggle(pl) }}/> : <p className="empty-note">暂无线索。</p>}
      </Card>

      <Card span={4} title="跨平台共振" note="名称 × 平台的线索数">
        {resOption ? <EChart option={resOption} label="名称在各平台被提到的线索数" onClick={p => onEntity(matrix!.rows[(p as unknown as { value: number[] }).value[1]].name)}/> : <p className="empty-note">暂时没有跨平台出现的名称。</p>}
        {data.resonance.topics.length > 0 && <div className="dash-topics">简报话题：{data.resonance.topics.slice(0, 3).map(t => <button key={t.title} disabled={!t.lead_event_id} onClick={() => t.lead_event_id && onOpen(t.lead_event_id)} title={t.platforms.map(name).join(' · ')}>{t.title} · {t.platforms.length} 个平台</button>)}</div>}
      </Card>
      <Card span={4} title="长线话题" note={`连续多天在榜 · 最近 ${shownDays.length} 天`}>
        {!data.long_running.length ? <p className="empty-note">{short ? `数据积累中：目前只有 ${data.history_days} 天数据，至少需要 2 天才能判断。` : '最近没有连续多天在榜的线索。'}</p> :
          <div className="presence" style={{ '--n': shownDays.length } as CSSProperties}>
            <span/>{shownDays.map(d => <span key={d} className="day">{d.slice(3)}</span>)}
            {data.long_running.slice(0, 6).map(l => { const dim = { opacity: touches(l.platforms) ? 1 : .3 }
              return <Fragment key={l.id}>
                <button className="link-button name" style={dim} onClick={() => onOpen(l.id)} title={l.title}>{l.title}</button>
                {l.presence.slice(-shownDays.length).map((v, i) => <span key={i} style={dim} className={v ? 'cell on' : 'cell'}/>)}
                <span className="tag" style={dim}>在榜 {l.days} 天 · {l.platforms.map(name).join(' / ')}</span>
              </Fragment> })}
          </div>}
      </Card>
      <Card span={4} title="我的选题进度" note="点一层查看是哪些">
        {funnelOption && <EChart option={funnelOption} label="选题从收藏到制作的各阶段数量" onClick={p => { const k = data.pipeline[p.dataIndex].key; setStage(s => s === k ? null : k) }}/>}
        {picked && <div className="stage-list"><b>{picked.label} · {picked.count} 条</b>{picked.events.length ? <ul>{picked.events.map(e => <li key={e.id}><button className="link-button" onClick={() => onOpen(e.id)}>{e.title}</button></li>)}</ul> : <p className="muted">暂无</p>}</div>}
      </Card>

      <Card span={5} title="热点雷达" note="越靠近圆心热度排名越高 · 扇区 = 平台">
        {sectors.length ? <><Radar hot={data.hot} sectors={sectors} names={platforms} sel={sel} onOpen={onOpen}/>
          <div className="scope-legend"><span><i style={{ background: TREND.rising }}/>上升</span><span><i style={{ background: TREND.new }}/>新出现</span><span><i style={{ background: TREND.flat }}/>平稳</span></div></> :
          <p className="empty-note">有多源报道的事件后，雷达上会出现光点。</p>}
      </Card>
      <Card span={7} title={tab === 'hot' ? '多源报道热榜' : '增速最快'} extra={<div className="dash-tabs" role="group" aria-label="榜单"><button aria-pressed={tab === 'hot'} onClick={() => setTab('hot')}>热榜</button><button aria-pressed={tab === 'momentum'} onClick={() => setTab('momentum')}>增速</button></div>}>
        {tab === 'hot' ? (!data.hot.length ? <p className="empty-note">最近 48 小时还没有被两个以上独立来源同时报道的事件。</p> :
          <ol className="hot-list">{data.hot.slice(0, 8).map((h, i) => <li key={h.id} style={{ opacity: touches(h.platforms) ? 1 : .3 }}>
            <span className="rk">{i + 1}</span>
            <span className="t"><button className="link-button" onClick={() => onOpen(h.id)}>{h.title}</button><small>{h.sources} 个独立来源 · {h.platforms.map(name).join(' / ')}{h.reports > 1 ? ` · 合并 ${h.reports} 条报道` : ''}</small></span>
            <span className="bar"><i style={{ width: `${h.heat / maxHeat * 100}%` }}/></span>
            <span className={`hot-badge ${h.trend === 'rising' ? 'up' : h.trend === 'new' ? 'new' : ''}`} title={`热度 ${h.heat}，6 小时前 ${h.heat_prev}`}>{h.trend === 'new' ? '新' : h.trend === 'rising' ? `上升${h.trend_pct != null ? ` +${h.trend_pct}%` : ''}` : `热度 ${h.heat.toFixed(1)}`}</span>
          </li>)}</ol>) :
          (!data.momentum.length ? <p className="empty-note">同一条线索要被扫描到两次以上才能算增速，下次扫描后会出现。</p> :
          <ol className="hot-list">{data.momentum.map((m, i) => <li key={m.id + m.platform} style={{ opacity: touches([m.platform]) ? 1 : .3 }}>
            <span className="rk">{i + 1}</span>
            <span className="t"><button className="link-button" onClick={() => onOpen(m.id)}>{m.title}</button><small>{name(m.platform)} · 当前 {compact(m.value)} {m.unit} · {m.hours} 小时内 +{compact(m.delta)}</small></span>
            <span className="bar"><i style={{ width: `${Math.min(100, m.vs_typical / Math.max(...data.momentum.map(x => x.vs_typical)) * 100)}%` }}/></span>
            <span className="hot-badge up" title={`约每小时 +${compact(m.rate)} ${m.unit}`}>{m.vs_typical >= 1.5 ? `平时的 ${m.vs_typical} 倍` : `+${compact(m.rate)}/小时`}</span>
          </li>)}</ol>)}
      </Card>
    </div>

    {data.latest.length > 0 && <div className="ticker" aria-label="最新线索"><b>最新</b><div className="ticker-track"><div className="ticker-run">{ticker('')}{data.latest.length >= 4 && ticker('-2')}</div></div></div>}
    <div className="dash-foot"><span>来源正常 {st.sources_healthy}/{st.sources_enabled}</span><span className={st.failed_tasks_24h ? 'warn' : ''}>近 24 小时失败任务 {st.failed_tasks_24h}</span><span>今日简报 {stamp(st.last_brief_at)}</span><span>已 AI 加工 {st.digested}/{st.collected_in_window}</span><span title={`只统计 AI 加工过、不属于大众热点、相关度 ≥ ${st.min_relevance} 的科技/AI 线索`}>已过滤非科技/AI 内容 {st.filtered_out} 条</span></div>
  </div>
}
