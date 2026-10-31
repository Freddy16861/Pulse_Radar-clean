import { Fragment, useEffect, useId, useMemo, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from 'react'
import * as echarts from 'echarts/core'
import { BarChart, EffectScatterChart, FunnelChart, HeatmapChart, LineChart, PieChart, ScatterChart } from 'echarts/charts'
import { GridComponent, LegendComponent, MarkAreaComponent, TitleComponent, TooltipComponent, VisualMapComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsOption } from 'echarts'
import { t, useLang, useTranslationVersion } from './i18n'
import { tr } from './i18n/translate'
import { compact } from './labels'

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
const trendName = (k: string) => t(`dash.trend.${k}`)
const trendOf = (t: string) => t === 'rising' || t === 'new' ? t : 'flat'
const AX = '#98a4b1', GRID = '#eef1f4', T1 = '#1d2b38', T2 = '#475767'
const MONO = 'ui-monospace, "Cascadia Code", Consolas, monospace'
const MAX_SERIES = 8
const ranges = [7, 14, 30]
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
    <canvas ref={canvas} role="img" aria-label={t('dash.radarAria')}/>
    {tip && <div className="scope-tip" style={{ left: tip.x, top: tip.y }}>{tr(tip.h.title)}<small>{t('dash.radarTip', { heat: tip.h.heat.toFixed(1), n: tip.h.sources, trend: trendName(trendOf(tip.h.trend)) })}</small></div>}
  </div>
}

function Card({ span, title, note, extra, children }: { span: number; title: string; note?: string; extra?: ReactNode; children: ReactNode }) {
  return <section className={`dash-card span-${span}`}><div className="card-head"><h2>{title}</h2>{extra || (note && <small>{note}</small>)}</div>{children}</section>
}

export function Dashboard({ stamp, platforms, onOpen, onEntity }: Props) {
  const lang = useLang()
  const ver = useTranslationVersion()
  const [days, setDays] = useState(7)
  const [data, setData] = useState<Insights | null>(null)
  const [error, setError] = useState('')
  const [sel, setSel] = useState<string | null>(null)
  const [stage, setStage] = useState<string | null>(null)
  const [tab, setTab] = useState<'hot' | 'momentum'>('hot')
  useEffect(() => {
    const controller = new AbortController()
    const load = () => fetch(`/api/insights?days=${days}`, { signal: controller.signal })
      .then(r => r.ok ? r.json() : Promise.reject(new Error(t('dash.loadFailed'))))
      .then(d => { setData(d); setError('') })
      .catch(e => { if (e.name !== 'AbortError') setError(e.message) })
    void load()
    const timer = window.setInterval(load, 60000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [days])
  const name = (p: string) => platforms[p] || p
  const stageLabel = (s: Stage) => t(`dash.stage.${s.key}`)
  const touches = (ps: string[]) => !sel || ps.includes(sel)
  const toggle = (p: string) => setSel(s => s === p ? null : p)

  // Volume: the largest platforms get their own series; the long tail folds into "other" unless it is the one being filtered.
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
      return { name: v.platform ? name(v.platform) : t('dash.other'), type: 'line', stack: 'v', smooth: .35, symbol: 'none', data: v.counts,
        lineStyle: { width: 1.5, color: c, opacity: lit ? 1 : .15 }, itemStyle: { color: c }, areaStyle: { color: vgrad(c, lit ? .32 : .04, lit ? .04 : 0) }, emphasis: { focus: 'series' },
        ...(i === 0 && data.day_labels.length > 2 ? { markArea: { silent: true, itemStyle: { color: 'rgba(47,122,115,.06)' }, label: { color: '#2f7a73', fontSize: 10 },
          data: [[{ name: t('dash.last24'), xAxis: data.day_labels[data.day_labels.length - 2] }, { xAxis: data.day_labels[data.day_labels.length - 1] }]] } } : {}) }
    }),
  }, [data, volume, sel, lang])

  const rising = useMemo(() => data ? [...data.rising.slice(0, 7)].reverse() : [], [data])
  const riseOption = useMemo<EChartsOption | null>(() => !rising.length ? null : {
    tooltip: { ...tooltip, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(47,122,115,.05)' } },
      formatter: (ps: unknown) => { const r = rising[(ps as ChartClick[])[0].dataIndex]
        return `<b>${esc(r.name)}</b><br>${t('dash.riseToday', { n: r.count })}${r.baseline != null ? t('dash.riseBase', { n: r.baseline }) : ''}<br>${esc(r.platforms.map(name).join(' / '))}<br><span style="color:${AX}">${t('dash.clickRelated')}</span>` } },
    grid: { left: 8, right: 56, top: 4, bottom: 4, containLabel: true },
    xAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: GRID } }, axisLabel },
    yAxis: { type: 'category', data: rising.map(r => r.name), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: T1, fontSize: 12, width: 80, overflow: 'truncate' } },
    series: [
      { type: 'bar', barWidth: 10, cursor: 'pointer', data: rising.map(r => { const c = r.is_new ? TREND.new : r.ratio && r.ratio >= 2 ? TREND.rising : '#c26b2c'
          return { value: r.count, itemStyle: { opacity: touches(r.platforms) ? 1 : .18, borderRadius: [0, 5, 5, 0], color: new echarts.graphic.LinearGradient(0, 0, 1, 0, [{ offset: 0, color: alpha(c, .2) }, { offset: 1, color: c }]) } } }),
        label: { show: true, position: 'right', fontFamily: MONO, fontSize: 11, formatter: (p: unknown) => { const r = rising[(p as ChartClick).dataIndex]; return r.is_new ? `{n|${t('heat.new')}}` : r.ratio ? `{x|${r.ratio}×}` : `{x|${r.count}}` },
          rich: { n: { color: TREND.new, fontWeight: 600 }, x: { color: T2 } } } },
      { type: 'scatter', symbol: 'rect', symbolSize: [2, 16], z: 5, silent: true, tooltip: { show: false },
        data: rising.map(r => ({ value: r.baseline ?? '-', itemStyle: { color: T1, opacity: touches(r.platforms) ? .7 : .12 } })) },
    ],
  }, [rising, sel, lang])

  const hotOption = useMemo<EChartsOption | null>(() => !data?.hot.length ? null : {
    tooltip: { ...tooltip, formatter: (p: unknown) => { const h = ((p as ChartClick).data as { h: Hot }).h
      return `<b>${esc(tr(h.title))}</b><br>${t('dash.hotTip', { heat: h.heat.toFixed(1), n: h.sources })}${h.reports > 1 ? t('dash.merged', { n: h.reports }) : ''}<br>${esc(h.platforms.map(name).join(' / '))}` } },
    legend: { top: 0, right: 0, icon: 'circle', itemWidth: 7, itemHeight: 7, itemGap: 8, textStyle: { color: T2, fontSize: 11 } },
    grid: { left: 30, right: 14, top: 26, bottom: 34 },
    xAxis: { type: 'value', minInterval: 1, name: t('dash.axisSources'), nameLocation: 'middle', nameGap: 20, nameTextStyle: { color: AX, fontSize: 11 }, splitLine: { lineStyle: { color: GRID } }, axisLabel,
      min: v => Math.max(0, v.min - 1), max: v => v.max + 1 },
    yAxis: { type: 'value', min: 0, splitLine: { lineStyle: { color: GRID } }, axisLabel },
    series: ['rising', 'new', 'flat'].map(k => ({
      name: trendName(k), type: k === 'flat' ? 'scatter' : 'effectScatter', cursor: 'pointer',
      rippleEffect: { scale: 2.4, brushType: 'stroke', period: 3.2 }, itemStyle: { color: TREND[k] },
      symbolSize: (v: number[]) => 7 + Math.min(v[2], 8) * 4,
      data: data.hot.filter(h => trendOf(h.trend) === k).map(h => ({ value: [h.sources, +h.heat.toFixed(2), h.reports], h,
        itemStyle: { color: alpha(TREND[k], .7), borderColor: TREND[k], borderWidth: 1, opacity: touches(h.platforms) ? 1 : .15 } })),
    })) as EChartsOption['series'],
  }, [data, sel, lang, ver])

  const shareOption = useMemo<EChartsOption | null>(() => !data?.volume.length ? null : {
    tooltip: { ...tooltip, formatter: (p: unknown) => { const q = p as { name: string; value: number; percent: number }; return t('dash.shareTip', { name: esc(q.name), n: q.value, pct: q.percent }) } },
    legend: { bottom: 0, type: 'scroll', icon: 'circle', itemWidth: 7, itemHeight: 7, itemGap: 10, textStyle: { color: T2, fontSize: 11 } },
    title: { text: String(data!.status.events_in_window), subtext: t('dash.leadsUnit'), left: 'center', top: '33%', textStyle: { color: T1, fontSize: 22, fontWeight: 700 }, subtextStyle: { color: AX, fontSize: 11 }, itemGap: 2 },
    series: [{ type: 'pie', roseType: 'radius', radius: ['32%', '70%'], center: ['50%', '44%'], cursor: 'pointer', itemStyle: { borderColor: '#fff', borderWidth: 2, borderRadius: 4 }, label: { show: false },
      data: data.volume.map(v => ({ name: name(v.platform), value: v.total, platform: v.platform, itemStyle: { color: colorOf(v.platform), opacity: !sel || sel === v.platform ? 1 : .18 } })) }],
  }, [data, sel, lang])

  // Keep the platforms where these names are talked about most, so the columns stay readable in a third of the row.
  const matrix = useMemo(() => {
    const m = data?.resonance.matrix
    if (!m) return null
    const cols = m.platforms.map((p, i) => ({ p, i, n: m.rows.reduce((s, r) => s + r.counts[i], 0) })).sort((a, b) => b.n - a.n).slice(0, 6).sort((a, b) => a.i - b.i)
    return { platforms: cols.map(c => c.p), rows: m.rows.map(r => ({ ...r, counts: cols.map(c => r.counts[c.i]) })) }
  }, [data])
  const resOption = useMemo<EChartsOption | null>(() => !matrix?.rows.length ? null : {
    tooltip: { ...tooltip, formatter: (p: unknown) => { const v = (p as { value: number[] }).value; return t('dash.resTip', { name: esc(matrix.rows[v[1]].name), platform: esc(name(matrix.platforms[v[0]])), n: v[2] }) } },
    grid: { left: 8, right: 4, top: 4, bottom: 24, containLabel: true },
    xAxis: { type: 'category', data: matrix.platforms.map(name), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: T2, fontSize: 11, interval: 0, width: 56, overflow: 'truncate' } },
    yAxis: { type: 'category', inverse: true, data: matrix.rows.map(r => r.name), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: T1, fontSize: 12, width: 80, overflow: 'truncate' } },
    visualMap: { show: false, min: 0, max: Math.max(1, ...matrix.rows.flatMap(r => r.counts)), inRange: { color: ['#f4f6f8', '#cfe8e3', '#8fcbbf', '#4ea596', '#2f7a73'] } },
    series: [{ type: 'heatmap', cursor: 'pointer', label: { show: true, fontFamily: MONO, fontSize: 11, color: T1, formatter: (p: unknown) => String((p as { value: number[] }).value[2] || '') },
      itemStyle: { borderColor: '#fff', borderWidth: 3, borderRadius: 5 }, emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(47,122,115,.35)' } },
      data: matrix.rows.flatMap((r, y) => r.counts.map((v, x) => ({ value: [x, y, v], itemStyle: { opacity: !sel || sel === matrix.platforms[x] ? 1 : .2 } }))) }],
  }, [matrix, sel, lang])

  const funnelOption = useMemo<EChartsOption | null>(() => !data ? null : {
    tooltip: { ...tooltip, formatter: (p: unknown) => { const q = p as { name: string; data: { count: number } }; return `${t('dash.funnelTip', { name: esc(q.name), n: q.data.count })}<br><span style="color:${AX}">${t('dash.clickWhich')}</span>` } },
    series: [{ type: 'funnel', left: 8, right: 8, top: 6, bottom: 6, minSize: '30%', gap: 4, sort: 'none', cursor: 'pointer',
      label: { position: 'inside', color: '#fff', fontWeight: 600, fontSize: 12, formatter: (p: unknown) => { const q = p as { name: string; data: { count: number; key: string } }; return `${t(`dash.stageShort.${q.data.key}`)}  ${q.data.count}` } },
      itemStyle: { borderWidth: 0 },
      // Funnel width follows the stage order, not the counts, so a stage with more items than the one before still reads as the next step.
      data: data.pipeline.map((s, i) => ({ name: stageLabel(s), key: s.key, value: data.pipeline.length - i, count: s.count, itemStyle: { color: vgrad(['#3d7cc9', '#2f9e8a', '#e0a526', '#7b61c9'][i % 4], 1, .78) } })) }],
  }, [data, lang])

  if (error && !data) return <div className="alert" role="alert">{error}</div>
  if (!data) return <div className="empty">{t('dash.loading')}</div>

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
    return <button key={e.id + copy} tabIndex={copy ? -1 : 0} onClick={() => onOpen(e.id)}><em style={{ '--c': colorOf(p) } as CSSProperties}>{name(p)}</em>{tr(e.title)}</button> })

  return <div className="dash">
    <div className="page-title"><div><div className="eyebrow">TRENDS</div><h1>{t('nav.dashboard')}</h1>
      <p className="muted">{t('dash.desc', { n: data.history_days })}</p></div>
      <div className="dash-tools">
        <span className="dash-live"><i aria-hidden="true"/>{t('dash.lastScan', { time: stamp(st.last_scan_at) })}</span>
        <div className="dash-seg" role="group" aria-label={t('dash.rangeAria')}>{ranges.map(r => <button key={r} aria-pressed={days === r} onClick={() => setDays(r)}>{t('dash.lastDays', { n: r })}</button>)}</div>
      </div></div>
    {error && <div className="alert" role="alert">{error}</div>}
    {!data.entities_ready && <div className="notice">{t('dash.entitiesPending')}</div>}

    {data.volume.length > 0 && <div className="dash-filters" role="group" aria-label={t('dash.filterAria')}><span>{t('dash.filter')}</span>
      {data.volume.map(v => <button key={v.platform} className="pchip" style={{ '--c': colorOf(v.platform) } as CSSProperties} aria-pressed={sel === v.platform} onClick={() => toggle(v.platform)}><i/>{name(v.platform)}</button>)}
      {sel && <button className="pchip" onClick={() => setSel(null)}>{t('dash.clearFilter')}</button>}</div>}

    <section className="dash-kpis" aria-label={t('dash.kpiAria')}>
      <Kpi label={t('dash.kpi.leads')} value={st.events_in_window.toLocaleString(lang)} sub={pct != null ? t('dash.kpi.vsPrev', { pct: `${pct >= 0 ? '+' : ''}${pct}` }) : t('dash.kpi.filtered', { n: st.filtered_out })} tone={pct == null ? '' : pct >= 0 ? 'up' : 'dn'} color="#2f7a73" spark={data.daily_events}/>
      <Kpi label={t('dash.kpi.rising')} value={data.rising.length} unit={t('unit.names')} sub={t('dash.kpi.newN', { n: data.rising.filter(r => r.is_new).length })} tone="up" color="#c8463a" spark={risingDaily}/>
      <Kpi label={t('dash.kpi.multi')} value={data.hot.length} unit={t('unit.events')} sub={t('dash.kpi.risingN', { n: data.hot.filter(h => h.trend === 'rising').length })} color="#c26b2c"/>
      <Kpi label={t('dash.kpi.cross')} value={data.resonance.topics.length + data.resonance.entities.length} unit={t('unit.names')} sub={t('dash.kpi.topicsNames')} color="#3d7cc9"/>
      <Kpi label={t('dash.kpi.sources')} value={st.sources_healthy} unit={`/${st.sources_enabled}`} sub={st.sources_healthy < st.sources_enabled ? t('dash.kpi.sourcesBad', { n: st.sources_enabled - st.sources_healthy }) : t('dash.kpi.allOk')} tone={st.sources_healthy < st.sources_enabled ? 'warn' : 'up'} color="#b7791f"/>
      <Kpi label={t('dash.kpi.ideas')} value={stageOf('idea_not_produced')?.count ?? 0} unit={t('unit.items')} sub={t('dash.kpi.producedWeek', { n: stageOf('produced_week')?.count ?? 0 })} color="#7b61c9"/>
    </section>

    <div className="dash-grid">
      <Card span={3} title={t('dash.volume')} note={t('dash.volume.note')}>
        {volOption ? <EChart option={volOption} label={t('dash.volume.aria')}/> : <p className="empty-note">{t('dash.volume.empty')}</p>}
      </Card>
      <Card span={3} title={t('dash.rise')} note={short ? t('dash.rise.noteShort') : t('dash.rise.note')}>
        {riseOption ? <EChart option={riseOption} label={t('dash.rise.aria')} onClick={p => p.seriesIndex === 0 && onEntity(rising[p.dataIndex].name)}/> : <p className="empty-note">{t('dash.rise.empty')}</p>}
      </Card>
      <Card span={3} title={t('dash.heat')} note={t('dash.heat.note')}>
        {hotOption ? <EChart option={hotOption} label={t('dash.heat.aria')} onClick={p => onOpen((p.data as { h: Hot }).h.id)}/> : <p className="empty-note">{t('dash.hot.empty')}</p>}
      </Card>
      <Card span={3} title={t('dash.share')} note={t('dash.share.note')}>
        {shareOption ? <EChart option={shareOption} label={t('dash.share.aria')} onClick={p => { const pl = (p.data as { platform: string }).platform; if (pl) toggle(pl) }}/> : <p className="empty-note">{t('dash.share.empty')}</p>}
      </Card>

      <Card span={4} title={t('dash.kpi.cross')} note={t('dash.res.note')}>
        {resOption ? <EChart option={resOption} label={t('dash.res.aria')} onClick={p => onEntity(matrix!.rows[(p as unknown as { value: number[] }).value[1]].name)}/> : <p className="empty-note">{t('dash.res.empty')}</p>}
        {data.resonance.topics.length > 0 && <div className="dash-topics">{t('dash.topics')}{data.resonance.topics.slice(0, 3).map(tp => <button key={tp.title} disabled={!tp.lead_event_id} onClick={() => tp.lead_event_id && onOpen(tp.lead_event_id)} title={tp.platforms.map(name).join(' · ')}>{tr(tp.title)} · {t('dash.platformsN', { n: tp.platforms.length })}</button>)}</div>}
      </Card>
      <Card span={4} title={t('dash.long')} note={t('dash.long.note', { n: shownDays.length })}>
        {!data.long_running.length ? <p className="empty-note">{short ? t('dash.long.short', { n: data.history_days }) : t('dash.long.empty')}</p> :
          <div className="presence" style={{ '--n': shownDays.length } as CSSProperties}>
            <span/>{shownDays.map(d => <span key={d} className="day">{d.slice(3)}</span>)}
            {data.long_running.slice(0, 6).map(l => { const dim = { opacity: touches(l.platforms) ? 1 : .3 }
              return <Fragment key={l.id}>
                <button className="link-button name" style={dim} onClick={() => onOpen(l.id)} title={tr(l.title)}>{tr(l.title)}</button>
                {l.presence.slice(-shownDays.length).map((v, i) => <span key={i} style={dim} className={v ? 'cell on' : 'cell'}/>)}
                <span className="tag" style={dim}>{t('dash.long.days', { n: l.days })} · {l.platforms.map(name).join(' / ')}</span>
              </Fragment> })}
          </div>}
      </Card>
      <Card span={4} title={t('dash.funnel')} note={t('dash.funnel.note')}>
        {funnelOption && <EChart option={funnelOption} label={t('dash.funnel.aria')} onClick={p => { const k = data.pipeline[p.dataIndex].key; setStage(s => s === k ? null : k) }}/>}
        {picked && <div className="stage-list"><b>{t('dash.stagePicked', { label: stageLabel(picked), n: picked.count })}</b>{picked.events.length ? <ul>{picked.events.map(e => <li key={e.id}><button className="link-button" onClick={() => onOpen(e.id)}>{tr(e.title)}</button></li>)}</ul> : <p className="muted">{t('dash.none')}</p>}</div>}
      </Card>

      <Card span={5} title={t('dash.radar')} note={t('dash.radar.note')}>
        {sectors.length ? <><Radar hot={data.hot} sectors={sectors} names={platforms} sel={sel} onOpen={onOpen}/>
          <div className="scope-legend"><span><i style={{ background: TREND.rising }}/>{trendName('rising')}</span><span><i style={{ background: TREND.new }}/>{trendName('new')}</span><span><i style={{ background: TREND.flat }}/>{trendName('flat')}</span></div></> :
          <p className="empty-note">{t('dash.radar.empty')}</p>}
      </Card>
      <Card span={7} title={tab === 'hot' ? t('dash.tab.hotTitle') : t('dash.tab.momentumTitle')} extra={<div className="dash-tabs" role="group" aria-label={t('dash.tab.aria')}><button aria-pressed={tab === 'hot'} onClick={() => setTab('hot')}>{t('dash.tab.hot')}</button><button aria-pressed={tab === 'momentum'} onClick={() => setTab('momentum')}>{t('dash.tab.momentum')}</button></div>}>
        {tab === 'hot' ? (!data.hot.length ? <p className="empty-note">{t('dash.hot.empty')}</p> :
          <ol className="hot-list">{data.hot.slice(0, 8).map((h, i) => <li key={h.id} style={{ opacity: touches(h.platforms) ? 1 : .3 }}>
            <span className="rk">{i + 1}</span>
            <span className="t"><button className="link-button" onClick={() => onOpen(h.id)}>{tr(h.title)}</button><small>{t('daily.sources', { n: h.sources })} · {h.platforms.map(name).join(' / ')}{h.reports > 1 ? t('dash.mergedReports', { n: h.reports }) : ''}</small></span>
            <span className="bar"><i style={{ width: `${h.heat / maxHeat * 100}%` }}/></span>
            <span className={`hot-badge ${h.trend === 'rising' ? 'up' : h.trend === 'new' ? 'new' : ''}`} title={t('dash.hotBadgeTip', { heat: h.heat, prev: h.heat_prev })}>{h.trend === 'new' ? t('heat.new') : h.trend === 'rising' ? `${t('heat.rising')}${h.trend_pct != null ? ` +${h.trend_pct}%` : ''}` : t('heat.value', { v: h.heat.toFixed(1) })}</span>
          </li>)}</ol>) :
          (!data.momentum.length ? <p className="empty-note">{t('dash.mom.empty')}</p> :
          <ol className="hot-list">{data.momentum.map((m, i) => <li key={m.id + m.platform} style={{ opacity: touches([m.platform]) ? 1 : .3 }}>
            <span className="rk">{i + 1}</span>
            <span className="t"><button className="link-button" onClick={() => onOpen(m.id)}>{tr(m.title)}</button><small>{t('dash.mom.line', { platform: name(m.platform), value: compact(m.value), unit: t(`unit.${m.unit}`), hours: m.hours, delta: compact(m.delta) })}</small></span>
            <span className="bar"><i style={{ width: `${Math.min(100, m.vs_typical / Math.max(...data.momentum.map(x => x.vs_typical)) * 100)}%` }}/></span>
            <span className="hot-badge up" title={t('dash.mom.rateTip', { rate: compact(m.rate), unit: t(`unit.${m.unit}`) })}>{m.vs_typical >= 1.5 ? t('dash.mom.times', { n: m.vs_typical }) : t('dash.mom.perHour', { rate: compact(m.rate) })}</span>
          </li>)}</ol>)}
      </Card>
    </div>

    {data.latest.length > 0 && <div className="ticker" aria-label={t('dash.latestAria')}><b>{t('dash.latest')}</b><div className="ticker-track"><div className="ticker-run">{ticker('')}{data.latest.length >= 4 && ticker('-2')}</div></div></div>}
    <div className="dash-foot"><span>{t('dash.foot.sources', { ok: st.sources_healthy, total: st.sources_enabled })}</span><span className={st.failed_tasks_24h ? 'warn' : ''}>{t('dash.foot.failed', { n: st.failed_tasks_24h })}</span><span>{t('dash.foot.brief', { time: stamp(st.last_brief_at) })}</span><span>{t('dash.foot.digested', { done: st.digested, total: st.collected_in_window })}</span><span title={t('dash.foot.filteredTip', { n: st.min_relevance })}>{t('dash.foot.filtered', { n: st.filtered_out })}</span></div>
  </div>
}
