import { useState } from 'react'

// 按节奏判断断更 (backend/app/cadence.py): each feed against its own rhythm, not a fixed window. Unknown is not a fault.
export type FeedHealthRow = {
  url: string; name: string; status: 'ok' | 'stale' | 'unknown'; reason: 'not_read' | 'none_in_window' | 'too_few_days' | null
  days: number; last_day: string | null; silent_days: number | null; median_gap_days: number | null; last_entry_day: string | null
}

const day = (d: string | null) => d ? d.slice(5).replace('-', '/') : ''
const gap = (n: number | null) => n === null ? '' : n <= 1 ? '几乎每天' : `约每 ${Number.isInteger(n) ? n : n.toFixed(1)} 天`
function describe(row: FeedHealthRow) {
  if (row.status === 'stale') return `可能断更：已 ${row.silent_days} 天没有新内容，平时${gap(row.median_gap_days)}更新（最近 ${day(row.last_day)}）`
  if (row.status === 'ok') return `正常：平时${gap(row.median_gap_days)}更新，最近 ${day(row.last_day)}`
  if (row.reason === 'not_read') return '节奏未知：还没有成功完整读取过'
  if (row.reason === 'none_in_window') return `节奏未知：近 90 天没有新内容${row.last_entry_day ? `（最近一篇 ${row.last_entry_day}）` : ''}`
  return `节奏未知：近 90 天只有 ${row.days} 个产出日，至少 4 个才判断`
}

export function FeedHealth({ rows }: { rows: FeedHealthRow[] }) {
  const [open, setOpen] = useState(false)
  if (!rows.length) return null
  const count = (status: string) => rows.filter(r => r.status === status).length
  const stale = rows.filter(r => r.status === 'stale')
  return <div className="feed-health">
    <button className="text-button" onClick={() => setOpen(!open)} title="按每个订阅源自己的更新节奏判断：近 90 天产出日的中位间隔，静默超过 4 倍算可能断更；判断不出节奏的不算故障">
      更新节奏：{count('ok')} 正常{stale.length > 0 && ` · ${stale.length} 可能断更`}{count('unknown') > 0 && ` · ${count('unknown')} 未知`} {open ? '▴' : '▾'}
    </button>
    {!open && stale.map(r => <p key={r.url} className="warn-text">{r.name || r.url} · {describe(r)}</p>)}
    {open && <ul>{rows.map(r => <li key={r.url} className={`cadence-${r.status}`}><span>{r.name || r.url}</span><small>{describe(r)}</small></li>)}</ul>}
  </div>
}
