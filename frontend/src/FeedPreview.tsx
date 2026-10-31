import { t, getLanguage } from './i18n'

// "试抓": what one feed or web list would give a scan, before it is added (POST /api/sources/preview). Nothing is stored.
export type PreviewItem = { title: string; url: string; published_at: string | null; summary: string | null; in_window: boolean }
export type Preview = { title: string | null; final_url: string; total: number; recent: number; window_hours: number; items: PreviewItem[] }

const when = (date: string | null) => date
  ? new Intl.DateTimeFormat(getLanguage(), { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(new Date(date))
  : t('preview.noDate')

export function PreviewResult({ preview }: { preview: Preview }) {
  const days = Math.round(preview.window_hours / 24)
  return <div className="preview-result">
    <p className="preview-summary">{preview.title && <strong>{preview.title} · </strong>}{t('preview.summary', { total: preview.total, days, recent: preview.recent })}{preview.items.length < preview.total && t('preview.firstN', { n: preview.items.length })}</p>
    <ol>{preview.items.map(item => <li key={item.url} className={item.in_window ? '' : 'stale'}>
      <a href={item.url} target="_blank" rel="noreferrer">{item.title}</a>
      <small>{when(item.published_at)}{!item.in_window && t('preview.outOfWindow', { days })}</small>
      {item.summary && <p>{item.summary}</p>}
    </li>)}</ol>
  </div>
}
