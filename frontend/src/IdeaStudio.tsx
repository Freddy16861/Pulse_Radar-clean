import { useEffect, useState } from 'react'
import { Download, Save, Sparkles } from 'lucide-react'

export type IdeaDraft = {id:string;version:number;markdown:string;created_at:string}
type Props = {drafts:IdeaDraft[];enabled:boolean;busy:boolean;onGenerate:()=>void;onSave:(id:string,text:string)=>Promise<void>}

export function IdeaStudio({drafts,enabled,busy,onGenerate,onSave}:Props) {
  const [active,setActive]=useState('')
  const [text,setText]=useState('')
  const [editing,setEditing]=useState(false)
  const chosen=drafts.find(d=>d.id===active) || drafts[0]
  useEffect(()=>{if(chosen){setText(chosen.markdown);setActive(chosen.id)}},[chosen?.id])
  return <section className="panel idea-studio"><div className="section-heading"><div><h2>创意工作室</h2><p className="muted">用频道画像，把研究变成三种不同的表达。</p></div><button className="primary" disabled={!enabled || busy} onClick={onGenerate}><Sparkles size={15}/>生成选题</button></div>
    {!enabled ? <p className="muted">完成一次研究后，即可基于事实与证据生成视频角度。</p> : !chosen ? <p className="muted">生成内容包含标题、开场、画面建议、结构、依据和素材需求；生成前可在设置中调整频道画像。</p> : <>
      <div className="draft-toolbar"><select aria-label="创意稿版本" value={chosen.id} onChange={e=>{setActive(e.target.value);setEditing(false)}}>{drafts.map(d=><option value={d.id} key={d.id}>版本 {d.version}</option>)}</select><button onClick={()=>setEditing(!editing)}>{editing?'查看预览':'编辑草稿'}</button><a className="download-link" href={`/api/ideas/${chosen.id}/export.md`}><Download size={14}/>导出 Markdown</a></div>
      {editing ? <><label className="sr-only" htmlFor="idea-markdown">编辑创意稿 Markdown</label><textarea id="idea-markdown" className="draft-editor" value={text} onChange={e=>setText(e.target.value)}/><button disabled={busy} onClick={()=>void onSave(chosen.id,text).then(()=>setEditing(false)).catch(()=>{})}><Save size={14}/>保存为新版本</button></> : <pre className="markdown-preview">{chosen.markdown}</pre>}
    </>}
  </section>
}
