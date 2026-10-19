// "试抓": what one feed or web list would give a scan, before it is added (POST /api/sources/preview). Nothing is stored.
export type PreviewItem = { title: string; url: string; published_at: string | null; summary: string | null; in_window: boolean }
export type Preview = { title: string | null; final_url: string; total: number; recent: number; window_hours: number; items: PreviewItem[] }

const when = (date: string | null) => date
  ? new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(new Date(date))
  : '无发布时间'

export function PreviewResult({ preview }: { preview: Preview }) {
  const days = Math.round(preview.window_hours / 24)
  return <div className="preview-result">
    <p className="preview-summary">{preview.title && <strong>{preview.title} · </strong>}共 {preview.total} 条，近 {days} 天 {preview.recent} 条会进入扫描{preview.items.length < preview.total && `；下面是前 ${preview.items.length} 条`}</p>
    <ol>{preview.items.map(item => <li key={item.url} className={item.in_window ? '' : 'stale'}>
      <a href={item.url} target="_blank" rel="noreferrer">{item.title}</a>
      <small>{when(item.published_at)}{!item.in_window && ` · 超过 ${days} 天或无日期，扫描不收`}</small>
      {item.summary && <p>{item.summary}</p>}
    </li>)}</ol>
  </div>
}
