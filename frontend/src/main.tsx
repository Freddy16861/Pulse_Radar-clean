import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Radar, ListTodo, Settings, ArrowUpRight, Search, RefreshCw, Bookmark, ArrowLeft, Check, CircleAlert, X, Sparkles, Download, CircleDot, LayoutDashboard, Newspaper } from 'lucide-react'
import './style.css'
import { IdeaStudio, type IdeaDraft } from './IdeaStudio'
import { Dashboard } from './Dashboard'
import { Brief } from './Brief'
import { SourceFeeds } from './SourceFeeds'
import { metricText, leadSignal } from './signals'

type Source = { id: string; name: string; platform: string; enabled: boolean; last_success_at: string | null; last_error: string | null; consecutive_failures: number; config_json: { channels?: { id: string; name: string }[]; feeds?: { url: string; name: string }[] } }
type Task = { id: string; task_type: string; event_id: string | null; status: string; created_at: string; error_code: string | null }
type Signal = { id: string; title: string; canonical_url: string; platform: string; published_at: string | null; summary: string | null; byline: string | null; rank?: number; metrics?: Record<string, number> }
type Event = { id: string; title: string; canonical_url: string; first_seen_at: string; updated_at: string; platforms: string[]; stage: string; verified_state: string; signals: Signal[]; feedback: { action: string; note?: string }[]; reports?: Report[]; ideas?: IdeaDraft[]; score_json:{priority:number;basis:string;confidence:string}; insight_json: Insight | null }
type Insight = { title_zh: string; what: string; why: string; category: string; relevance: number; tags: string[]; basis: 'summary' | 'title_only'; model: string; processed_at: string }
type Report = { id: string; created_at: string; report_json: { brief: string; claims: { claim: string; status: string; evidence_urls: string[] }[]; why_it_matters: string[]; open_questions: string[]; audience_angles: string[]; insufficient_evidence: boolean } }
type Profile = {id: string; name: string; language: string; preferences_json: {topics?: string[]; tone?: string; duration_minutes?: number}}
const platforms: Record<string, string> = { hackernews: 'Hacker News', github: 'GitHub', huggingface: 'Hugging Face', v2ex: 'V2EX', bilibili: 'B站', youtube: 'YouTube', zhihu: '知乎', rss: 'RSS' }
const statuses: Record<string, string> = { queued: '排队中', running: '执行中', succeeded: '已完成', partial: '部分成功', failed: '失败', cancelling: '正在停止', cancelled: '已取消', interrupted: '运行中断' }
const errors: Record<string, string> = { source_unavailable: '来源暂时无法访问', source_layout_changed: '来源页面结构变化', rate_limited: '来源限制了请求频率', network_timeout: '网络请求超时', pi_unavailable: 'Pi 尚未连接', model_error: '模型执行失败', invalid_schema: 'AI 输出未通过校验', insufficient_evidence: '证据不足', source_cooldown: '所有来源都刚扫描过，还在间隔内（每个来源 1–2 小时一次），请稍后再扫', nothing_to_digest: '没有待加工的新内容', nothing_to_brief: '还没有可整理的内容，请先扫描并完成 AI 加工', some_feeds_failed: '部分订阅源读取失败', no_feeds_configured: '尚未配置频道或订阅源', auth_required: '来源要求登录', parse_failed: '来源内容无法解析', payload_too_large: '来源返回内容过大', feed_url_not_public: '订阅源必须是公网地址', invalid_feed_url: '订阅源地址无效', internal_error: '执行异常', task_timeout: '任务超时' }
const stamp = (date: string | null) => date ? new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(new Date(date)) : '尚未扫描'
async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, { ...options, headers: { 'Content-Type': 'application/json', ...options?.headers } })
  if (!response.ok) { const err = await response.json().catch(() => ({})); throw new Error(errors[err.error_code] || err.message || '请求失败') }
  return response.json()
}
const post = <T,>(path: string, body = {}) => api<T>(path, { method: 'POST', body: JSON.stringify(body) })

function App() {
  const [page, setPage] = useState('brief')
  const [briefVersion, setBriefVersion] = useState(0)
  const [items, setItems] = useState<Event[]>([])
  const [total, setTotal] = useState(0)
  const [sources, setSources] = useState<Source[]>([])
  const [tasks, setTasks] = useState<Task[]>([])
  const [query, setQuery] = useState('')
  const [platform, setPlatform] = useState('')
  const [filter, setFilter] = useState('')
  const [sort, setSort] = useState<'priority' | 'latest'>('priority')
  const [category, setCategory] = useState('')
  const [categories, setCategories] = useState<{category: string; count: number}[]>([])
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<Event | null>(null)
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [profile, setProfile] = useState<Profile | null>(null)
  const [liveTask, setLiveTask] = useState<string | null>(null)
  const [logs, setLogs] = useState<{id: string; text: string}[]>([])
  const [note,setNote] = useState('')
  const selectedId=useRef<string|null>(null)
  useEffect(()=>{selectedId.current=selected?.id || null},[selected?.id])
  const activeTasks = tasks.filter(t => ['running', 'queued', 'cancelling'].includes(t.status))
  const pageSize=20
  async function load(signal?: AbortSignal) {
    try {
      const [events, sourceRows, taskRows] = await Promise.all([
        api<{ items: Event[]; total: number }>(`/events?q=${encodeURIComponent(query)}&platform=${platform}&feedback=${filter}&category=${encodeURIComponent(category)}&offset=${offset}&limit=${pageSize}&sort=${sort}`, {signal}),
        api<Source[]>('/sources', {signal}), api<Task[]>('/tasks', {signal})
      ])
      api<{category: string; count: number}[]>('/categories', {signal}).then(setCategories).catch(() => {})
      setItems(events.items); setTotal(events.total); setSources(sourceRows); setTasks(taskRows)
      setLoading(false)
    } catch(e) { if (!(e instanceof DOMException && e.name === 'AbortError')) { setError((e as Error).message); setLoading(false) } }
  }
  const loadLatest=useRef(load)
  useEffect(()=>{loadLatest.current=load})
  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    const timer = window.setInterval(() => void load(controller.signal), 4000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [query, platform, filter, category, sort, offset, page])
  useEffect(() => { if (page === 'settings') api<Profile[]>('/profiles').then(p => setProfile(p[0])).catch(e => setError(e.message)) }, [page])
  useEffect(() => {
    if (!liveTask) return
    const stream = new EventSource(`/api/tasks/${liveTask}/stream`)
    const kinds = ['task_queued', 'task_started', 'source_started', 'source_finished', 'phase_changed', 'tool_started', 'tool_finished', 'task_succeeded', 'task_partial', 'task_failed', 'task_cancelled', 'task_interrupted']
    for (const kind of kinds) stream.addEventListener(kind, raw => {
      const record = JSON.parse((raw as MessageEvent).data)
      const p = record.payload_json
      const text = kind === 'source_finished' ? `${p.source_id} · ${p.count} 条 · ${p.error_code ? errors[p.error_code] || p.error_code : '完成'}` : p.summary || p.phase || p.tool || statuses[kind.replace('task_', '')] || kind
      setLogs(previous => previous.some(x => x.id === record.id) ? previous : [...previous.slice(-99), { id: record.id, text }])
      if (['task_succeeded', 'task_partial', 'task_failed', 'task_cancelled', 'task_interrupted'].includes(kind)) {
        stream.close(); setLiveTask(null); void loadLatest.current()
        if (selectedId.current) void openEvent(selectedId.current)
      }
    })
    return () => stream.close()
  }, [liveTask])
  async function action(fn: () => Promise<void>) { setError(''); setBusy(true); try { await fn(); await load() } catch(e) { setError((e as Error).message) } finally { setBusy(false) } }
  async function scan(source_ids?: string[]) { await action(async () => { const t = await post<{task_id: string;created:boolean;skipped:{name:string;ready_at:string}[]}>('/scans', source_ids ? { source_ids } : {}); setLiveTask(t.task_id); setLogs([]); const skipped = t.skipped?.length ? `；${t.skipped.map(x => `${x.name}（${stamp(x.ready_at)} 后可再扫）`).join('、')} 刚扫过，本次跳过` : ''; setNotice(t.created ? `扫描已开始，完成后会自动 AI 加工并更新简报${skipped}。` : '已复用正在执行或间隔内最近完成的扫描，不重复请求来源。') }) }
  async function openEvent(id: string) { try { const event=await api<Event>(`/events/${id}`);setSelected(event);setNote(event.feedback[0]?.note || '') } catch(e) { setError((e as Error).message) } }
  async function feedback(event: Event, actionName: string) { await action(async () => { await post(`/events/${event.id}/feedback`, { action: actionName, note:event.feedback[0]?.note || '' }); if (selected) await openEvent(event.id) }) }
  async function research(event: Event) { await action(async () => { const t = await post<{task_id: string}>(`/events/${event.id}/research`); setLiveTask(t.task_id); setLogs([]); setNotice('研究已排队。运行阶段与来源会记录在任务中心。') }) }
  async function generateIdea(event:Event) { await action(async()=>{const t=await post<{task_id:string}>(`/events/${event.id}/ideas`);setLiveTask(t.task_id);setLogs([]);setNotice('选题已排队，将基于研究和当前频道画像生成。')}) }
  const nav = [{ id: 'brief', label: '今日简报', icon: Newspaper }, { id: 'today', label: '全部线索', icon: Radar }, { id: 'dashboard', label: '数据看板', icon: LayoutDashboard }, { id: 'tasks', label: '任务中心', icon: ListTodo }, { id: 'settings', label: '设置与健康', icon: Settings }]
  const healthy = sources.filter(s => s.last_success_at && !s.last_error).length
  const title = selected ? '事件工作台' : nav.find(n => n.id === page)?.label
  return <div className="app-shell">
    <aside className="sidebar"><a href="#" className="brand" onClick={() => {setSelected(null);setPage('brief')}}><div className="brand-icon"><Radar size={24}/></div><div>PulseRadar<small>脉冲雷达 · 个人情报台</small></div></a>
      <div className="nav-label">工作空间</div><nav>{nav.map(n => <button key={n.id} className={!selected && page === n.id ? 'nav active' : 'nav'} onClick={() => {setSelected(null);setPage(n.id);setOffset(0)}}><n.icon size={18}/>{n.label}{n.id === 'tasks' && activeTasks.length > 0 && <span className="count">{activeTasks.length}</span>}</button>)}</nav>
      <div className="sidebar-bottom"><span className="dot"/> 本机工作空间<small>资料保存在此电脑<br/>不自动发布内容</small></div>
    </aside>
    <main><header><div className="breadcrumb">工作空间 <span>/</span> {title}</div><span className="local-badge"><CircleDot size={13}/> LOCAL</span></header>
      <section className="content">
      {error && <div className="alert" role="alert"><CircleAlert size={18}/>{error}<button aria-label="关闭错误提示" onClick={() => setError('')}><X size={16}/></button></div>}
      {notice && <div className="notice" role="status"><Check size={17}/>{notice}<button aria-label="关闭提示" onClick={() => setNotice('')}><X size={16}/></button></div>}
      {selected ? <><button className="text-button" onClick={() => setSelected(null)}><ArrowLeft size={16}/>返回列表</button><div className="detail-title"><div className="eyebrow">EVENT WORKBENCH</div><h1>{selected.insight_json?.title_zh || selected.title}</h1>{selected.insight_json && selected.insight_json.title_zh !== selected.title && <p className="card-original">{selected.title}</p>}<div className="muted">首次发现 {stamp(selected.first_seen_at)} · {selected.platforms.map(p => platforms[p] || p).join(' / ')}</div></div>{selected.insight_json && <section className="panel insight-panel"><div className="insight-head"><span className="category-tag">{selected.insight_json.category}</span><span className="muted">频道相关度 {selected.insight_json.relevance} · AI 根据{selected.insight_json.basis === 'title_only' ? '标题（无简介）' : '来源标题与简介'}整理，未核实事实</span></div><p className="insight-what">{selected.insight_json.what}</p>{selected.insight_json.why && <p className="card-why"><Sparkles size={13}/>{selected.insight_json.why}</p>}{selected.insight_json.tags.length > 0 && <div className="card-stats">{selected.insight_json.tags.map(x => <span key={x}>#{x}</span>)}</div>}</section>}
        <div className="workbench"><section className="panel"><h2>原始来源</h2><span className="tag amber">原始信号 · 尚未核实</span><p className="muted">来源内容是研究线索，页面热度不代表事实已获验证。</p>{selected.signals.map(s => <div className="source-item" key={s.id}><a className="source-link" href={s.canonical_url} target="_blank" rel="noreferrer"><span><small className={`platform ${s.platform}`}>{platforms[s.platform] || s.platform}</small> {s.title}</span><ArrowUpRight size={16}/></a>{s.summary && <p className="source-summary">{s.summary}</p>}<div className="card-stats">{s.byline && <span className="byline">{s.byline}</span>}{metricText(s).map(x => <span key={x}>{x}</span>)}{s.published_at && <span>发布于 {stamp(s.published_at)}</span>}</div></div>)}<div className="actions"><button onClick={() => void feedback(selected, 'saved')}><Bookmark size={15}/>收藏</button><button onClick={() => void feedback(selected, 'produced')}>已制作</button><button onClick={() => void feedback(selected, 'ignored')}>忽略</button></div></section>
        <section className="panel"><div className="section-heading"><h2>研究与证据</h2><button className="primary" disabled={busy} onClick={() => void research(selected)}><Sparkles size={15}/>深度研究</button></div>{!selected.reports?.length ? <div className="empty compact"><Sparkles size={28}/><h3>从线索走向事实</h3><p>触发研究后，在这里查看事实摘要、证据与待核实问题。</p></div> : selected.reports.map(report => <article className="report" key={report.id}><small className="muted">研究于 {stamp(report.created_at)}</small><p>{report.report_json.brief}</p>{report.report_json.insufficient_evidence && <p className="tag amber">证据不足，请谨慎引用</p>}{report.report_json.claims.map((c, i) => <div className="claim" key={i}><span className="tag">{c.status}</span><p>{c.claim}</p>{c.evidence_urls.map(url => <a href={url} target="_blank" rel="noreferrer" key={url}>证据来源 <ArrowUpRight size={12}/></a>)}</div>)}<h3>仍需核实</h3>{report.report_json.open_questions.map((x,i) => <p key={i}>{x}</p>)}<h3>制作角度</h3>{report.report_json.audience_angles.map((x,i) => <p key={i}>{x}</p>)}</article>)}</section></div>
        <IdeaStudio key={selected.id} drafts={selected.ideas || []} enabled={Boolean(selected.reports?.length)} busy={busy} onGenerate={() => void generateIdea(selected)} onSave={async(id,text) => {setBusy(true);setError('');try{await api(`/ideas/${id}`,{method:'PATCH',body:JSON.stringify({markdown:text})});await openEvent(selected.id);setNotice('草稿已保存为新版本，原版本仍保留。')}catch(e){setError((e as Error).message);throw e}finally{setBusy(false)}}}/>
        <section className="panel notes-panel"><h2>个人备注</h2><label className="sr-only" htmlFor="event-note">事件备注</label><textarea id="event-note" value={note} maxLength={2000} onChange={e=>setNote(e.target.value)} placeholder="记录你的判断、待验证点或制作想法…"/><button disabled={busy} onClick={()=>void action(async()=>{await post(`/events/${selected.id}/feedback`,{action:selected.feedback[0]?.action || 'later',note});setNotice('备注已保存')})}>保存备注</button></section>
      </> : page === 'brief' ? <Brief stamp={stamp} platforms={platforms} refreshKey={`${tasks.find(t => t.task_type === 'brief' && t.status === 'succeeded')?.id}-${briefVersion}`} busy={busy} onGenerate={() => void action(async () => { const t = await post<{task_id: string}>('/briefs'); setLiveTask(t.task_id); setLogs([]); setNotice('简报生成已排队，通常一两分钟完成，完成后自动刷新。') })} onOpen={id => void openEvent(id)} onResearch={id => void research({ id } as Event)} onSave={e => void feedback(e as unknown as Event, e.feedback.some(f => f.action === 'saved') ? 'reset' : 'saved').then(() => setBriefVersion(v => v + 1))}/> : page === 'dashboard' ? <Dashboard stamp={stamp}/> : page === 'today' ? <>
        <div className="page-title"><div><div className="eyebrow">ALL LEADS</div><h1>全部线索</h1><p className="muted">各平台采集到的每一条线索，含 AI 整理的中文说明与分类；简报里没提到的内容都可以在这里找到。</p></div><div className="title-actions"><button disabled={busy || activeTasks.some(t => t.task_type === 'digest')} title="把尚未加工的新内容交给 AI 整理" onClick={() => void action(async () => { const t = await post<{task_id: string}>('/digest'); setLiveTask(t.task_id); setLogs([]); setNotice('AI 加工已排队，完成后卡片会显示中文说明和分类。') })}><Sparkles size={16} className={activeTasks.some(t => t.task_type === 'digest') ? 'spin' : ''}/>AI 加工</button><button className="primary" disabled={busy || activeTasks.some(t => t.task_type === 'scan')} onClick={() => void scan()}><RefreshCw size={16} className={activeTasks.some(t => t.task_type === 'scan') ? 'spin' : ''}/>立即扫描</button></div></div>
        <div className="stats"><div><span>当前候选</span><strong>{total}<small>个事件</small></strong></div><div><span>健康来源</span><strong>{healthy}<small>/ {sources.length} 个</small></strong></div><div><span>正在执行</span><strong>{activeTasks.length}<small>个任务</small></strong></div><div><span>来源异常</span><strong className={sources.some(s => s.last_error) ? 'warning' : ''}>{sources.filter(s => s.last_error).length}<small>个来源</small></strong></div></div>
        <div className="source-strip"><span className="strip-title">来源状态</span>{sources.map(s => <span key={s.id} className="source-status"><span className={`dot ${!s.enabled ? 'gray' : s.last_error ? 'red' : !s.last_success_at ? 'gray' : ''}`}/>{platforms[s.platform]}<small>{!s.enabled ? '已停用' : s.last_error ? '异常' : s.last_success_at ? stamp(s.last_success_at) : '待扫描'}</small></span>)}</div>
        <div className="section-heading"><div><h2>线索列表<span className="small-count">{total}</span></h2><p className="muted">{sort === 'priority' ? '按 AI 评估的频道相关度、榜位与新鲜度排序 · 启发式排序' : '按首次发现时间排序，最新的在前'} · 跨平台同链接已合并</p></div><label className="search"><Search size={17}/><input aria-label="搜索事件" placeholder="搜索标题或关键词…" value={query} onChange={e => {setQuery(e.target.value);setOffset(0)}}/></label></div>
        {categories.some(c => c.count) && <div className="chips category-chips">{[{category: '', count: categories.reduce((s, c) => s + c.count, 0)}, ...categories.filter(c => c.count)].map(c => <button key={c.category} className={category === c.category ? 'chip selected' : 'chip'} onClick={() => {setCategory(c.category);setOffset(0)}}>{c.category || '全部分类'}<small>{c.count}</small></button>)}</div>}<div className="filters"><div className="chips">{[['', '全部来源'], ...Object.entries(platforms)].map(([key, name]) => <button key={key} className={platform === key ? 'chip selected' : 'chip'} onClick={() => {setPlatform(key);setOffset(0)}}>{name}</button>)}</div><div className="filter-right"><div className="chips" role="group" aria-label="排序方式">{([['priority', '按相关度'], ['latest', '按最新']] as const).map(([key, label]) => <button key={key} className={sort === key ? 'chip selected' : 'chip'} aria-pressed={sort === key} onClick={() => {setSort(key);setOffset(0)}}>{label}</button>)}</div><select aria-label="筛选编辑状态" value={filter} onChange={e => {setFilter(e.target.value);setOffset(0)}}><option value="">发现列表</option><option value="saved">已收藏</option><option value="ignored">已忽略</option><option value="produced">已制作</option></select></div></div>
        {loading ? <div className="empty">正在读取本机数据…</div> : !items.length ? <div className="empty"><Radar size={42}/><h3>{query || filter || platform ? '还没有匹配的事件' : '你的下一条好选题，从这里开始'}</h3><p>{query || filter || platform ? '试试其他关键词或筛选条件。' : '点击立即扫描，从公开榜单和订阅源收集真实线索。'}</p></div> : <div className="event-grid">{items.map((event, index) => <article className="event-card" key={event.id}><div className="card-top"><div className="platform-tags">{event.insight_json && <span className="category-tag">{event.insight_json.category}</span>}{event.platforms.map(p => <span key={p} className={`platform ${p}`}>{platforms[p] || p}</span>)}</div><span className="card-index" title={event.score_json.basis}>参考优先级 {event.score_json.priority}</span></div>{(() => { const lead = leadSignal(event.signals); const stats = event.signals.flatMap(metricText); const ins = event.insight_json; return <><button className="card-title" onClick={() => void openEvent(event.id)}>{ins?.title_zh || event.title}</button>{ins && ins.title_zh !== event.title && <p className="card-original">{event.title}</p>}{ins ? <p className="card-summary">{ins.what}</p> : lead?.summary ? <p className="card-summary">{lead.summary}</p> : <p className="card-summary none">暂无简介，仅有标题</p>}{ins?.why && <p className="card-why"><Sparkles size={12}/>{ins.why}</p>}<div className="card-stats">{lead?.byline && <span className="byline">{lead.byline}</span>}{stats.slice(0, 3).map(x => <span key={x}>{x}</span>)}</div></> })()}<div className="card-meta">首次发现 {stamp(event.first_seen_at)}{event.insight_json ? <span className="tag" title={`由 ${event.insight_json.model} 根据来源标题与简介整理，未核实事实`}>{event.insight_json.basis === 'title_only' ? 'AI 整理 · 仅凭标题' : 'AI 整理 · 待核实'}</span> : <span className="tag">待核实</span>}</div><div className="card-footer"><a href={event.canonical_url} target="_blank" rel="noreferrer">原文 <ArrowUpRight size={14}/></a><div><button className={event.feedback.some(f => f.action === 'saved') ? 'icon saved' : 'icon'} aria-label={`收藏 ${event.title}`} onClick={() => void feedback(event, event.feedback.some(f => f.action === 'saved') ? 'reset' : 'saved')}><Bookmark size={16}/></button><button className="study" onClick={() => void openEvent(event.id)}>查看线索 →</button></div></div></article>)}</div>}
        {total > pageSize && <div className="pagination"><button disabled={offset === 0} onClick={() => setOffset(Math.max(0,offset-pageSize))}>上一页</button><span>{Math.floor(offset/pageSize)+1} / {Math.ceil(total/pageSize)}</span><button disabled={offset+pageSize >= total} onClick={() => setOffset(offset+pageSize)}>下一页</button></div>}
        <p className="footnote">排名与发现时间仅作为线索。未取得的发布时间、互动指标与事实结论保持未知。</p>
      </> : page === 'tasks' ? <><div className="page-title"><div><div className="eyebrow">EXECUTION LOG</div><h1>每一步，都有记录。</h1><p className="muted">查看真实执行状态、来源反馈与失败原因。</p></div></div><div className="task-layout"><section className="panel"><h2>最近任务</h2>{!tasks.length && <p className="muted">还没有任务，先扫描一次来源。</p>}{tasks.map(task => <div className="task-row" key={task.id}><div><strong>{task.task_type === 'scan' ? '来源扫描' : task.task_type === 'idea_studio' ? '视频选题' : task.task_type === 'digest' ? 'AI 加工' : task.task_type === 'brief' ? '生成简报' : '事件研究'}</strong><small>{stamp(task.created_at)} · {task.id.slice(0,8)}</small>{task.error_code && <p className="error-text">{errors[task.error_code] || task.error_code}</p>}</div><span className={`task-status ${task.status}`}>{statuses[task.status] || task.status}</span><button onClick={() => {setLiveTask(task.id);setLogs([])}}>记录</button>{['queued','running'].includes(task.status) && <button onClick={() => void action(async () => {await post(`/tasks/${task.id}/cancel`)})}>取消</button>}</div>)}</section><section className="panel"><h2>执行记录</h2>{!logs.length && <p className="muted">选择任务查看记录；运行中的任务持续更新。</p>}<div className="logs">{logs.map(log => <div key={log.id}><span className="dot"/>{log.text}</div>)}</div></section></div></> : <><div className="page-title"><div><div className="eyebrow">WORKSPACE HEALTH</div><h1>让雷达，稳定运转。</h1><p className="muted">只启用已验证的入口，保留每一次失败的真实原因。</p></div></div><div className="settings-grid"><section className="panel"><h2>来源与健康</h2>{sources.map(source => <div className="source-row" key={source.id}><div><strong>{source.name}</strong><small>最近成功：{stamp(source.last_success_at)}</small>{source.last_error && <p className="error-text">{errors[source.last_error] || source.last_error}</p>}{(source.platform === 'youtube' || source.platform === 'rss') && <SourceFeeds platform={source.platform} config={source.config_json} busy={busy} onSave={async patch => { setError(''); setBusy(true); try { await api(`/sources/${source.id}`, {method:'PATCH', body: JSON.stringify(patch)}); await load(); setNotice('已保存，下次扫描生效。') } catch(e) { setError((e as Error).message); throw e } finally { setBusy(false) } }}/>}</div><button aria-pressed={source.enabled} className={source.enabled ? 'toggle on' : 'toggle'} onClick={() => void action(async () => {await api(`/sources/${source.id}`, {method:'PATCH',body: JSON.stringify({enabled:!source.enabled})})})}>{source.enabled ? '已启用' : '已停用'}</button></div>)}<p className="muted">HN、GitHub、Hugging Face 通过 Agent Reach 指定的 Jina Reader 读取，可能包含上游缓存；B站、V2EX、知乎读取公开接口；YouTube 与 RSS 读取订阅源，只收近 7 天发布的内容。均无需登录。</p></section><section className="panel"><h2>本机数据</h2><p>数据存储于项目的 data 文件夹。</p><p className="muted">时区：Asia/Shanghai<br/>数据库时间：UTC<br/>自动扫描：07:30 / 12:30 / 18:30（运行中生效）</p><button onClick={() => void action(async () => { const result = await post<{file:string}>('/backup'); setNotice(`一致性备份已保存：${result.file}`) })}><Download size={15}/>创建数据库备份</button><h2 className="spaced">Pi 执行引擎</h2><p className="muted">研究任务按队列执行，不自动发布内容。可用性以实际运行结果为准。</p></section><section className="panel"><h2>频道画像</h2>{profile && <form onSubmit={e => {e.preventDefault();void action(async () => {await api(`/profiles/${profile.id}`,{method:'PUT',body:JSON.stringify(profile)});setNotice('频道画像已保存')})}}><label>频道名称<input value={profile.name} onChange={e => setProfile({...profile,name:e.target.value})}/></label><label>内容方向<input value={(profile.preferences_json.topics || []).join('、')} onChange={e => setProfile({...profile,preferences_json:{...profile.preferences_json,topics:e.target.value.split('、')}})}/></label><label>表达风格<input value={profile.preferences_json.tone || ''} onChange={e => setProfile({...profile,preferences_json:{...profile.preferences_json,tone:e.target.value}})}/></label><button type="submit" className="primary">保存画像</button></form>}</section></div></>}
      </section><footer>PulseRadar <span>让信息成为判断，让判断成为创作。</span></footer>
    </main>
  </div>
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>)
