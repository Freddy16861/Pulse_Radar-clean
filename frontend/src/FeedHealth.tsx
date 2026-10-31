import { useState } from 'react'
import { t, useLang } from './i18n'

// 按节奏判断断更 (backend/app/cadence.py): each feed against its own rhythm, not a fixed window. Unknown is not a fault.
export type FeedHealthRow = {
  url: string; name: string; status: 'ok' | 'stale' | 'unknown'; reason: 'not_read' | 'none_in_window' | 'too_few_days' | null
  days: number; last_day: string | null; silent_days: number | null; median_gap_days: number | null; last_entry_day: string | null
}

const day = (d: string | null) => d ? d.slice(5).replace('-', '/') : ''
const gap = (n: number | null) => n === null ? '' : n <= 1 ? t('health.daily') : t('health.everyN', { n: Number.isInteger(n) ? n : n.toFixed(1) })
function describe(row: FeedHealthRow) {
  if (row.status === 'stale') return t('health.stale', { days: row.silent_days ?? 0, gap: gap(row.median_gap_days), last: day(row.last_day) })
  if (row.status === 'ok') return t('health.ok', { gap: gap(row.median_gap_days), last: day(row.last_day) })
  if (row.reason === 'not_read') return t('health.notRead')
  if (row.reason === 'none_in_window') return t('health.none', { last: row.last_entry_day ? t('health.noneLast', { day: row.last_entry_day }) : '' })
  return t('health.few', { days: row.days })
}

export function FeedHealth({ rows }: { rows: FeedHealthRow[] }) {
  useLang()
  const [open, setOpen] = useState(false)
  if (!rows.length) return null
  const count = (status: string) => rows.filter(r => r.status === status).length
  const stale = rows.filter(r => r.status === 'stale')
  return <div className="feed-health">
    <button className="text-button" onClick={() => setOpen(!open)} title={t('health.tip')}>
      {t('health.summary', { ok: count('ok') })}{stale.length > 0 && t('health.summaryStale', { n: stale.length })}{count('unknown') > 0 && t('health.summaryUnknown', { n: count('unknown') })} {open ? '▴' : '▾'}
    </button>
    {!open && stale.map(r => <p key={r.url} className="warn-text">{r.name || r.url} · {describe(r)}</p>)}
    {open && <ul>{rows.map(r => <li key={r.url} className={`cadence-${r.status}`}><span>{r.name || r.url}</span><small>{describe(r)}</small></li>)}</ul>}
  </div>
}
