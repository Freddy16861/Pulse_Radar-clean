import { useEffect, useState } from 'react'
import { Download, Save, Sparkles } from 'lucide-react'
import { t, useLang } from './i18n'
import { tr } from './i18n/translate'

export type IdeaDraft = {id:string;version:number;markdown:string;created_at:string}
type Props = {drafts:IdeaDraft[];enabled:boolean;busy:boolean;onGenerate:()=>void;onSave:(id:string,text:string)=>Promise<void>}

export function IdeaStudio({drafts,enabled,busy,onGenerate,onSave}:Props) {
  useLang()
  const [active,setActive]=useState('')
  const [text,setText]=useState('')
  const [editing,setEditing]=useState(false)
  const chosen=drafts.find(d=>d.id===active) || drafts[0]
  useEffect(()=>{if(chosen){setText(chosen.markdown);setActive(chosen.id)}},[chosen?.id])
  return <section className="panel idea-studio"><div className="section-heading"><div><h2>{t('idea.title')}</h2><p className="muted">{t('idea.desc')}</p></div><button className="primary" disabled={!enabled || busy} onClick={onGenerate}><Sparkles size={15}/>{t('idea.generate')}</button></div>
    {!enabled ? <p className="muted">{t('idea.needResearch')}</p> : !chosen ? <p className="muted">{t('idea.hint')}</p> : <>
      <div className="draft-toolbar"><select aria-label={t('idea.versionAria')} value={chosen.id} onChange={e=>{setActive(e.target.value);setEditing(false)}}>{drafts.map(d=><option value={d.id} key={d.id}>{t('idea.version', { n: d.version })}</option>)}</select><button onClick={()=>setEditing(!editing)}>{editing?t('idea.preview'):t('idea.edit')}</button><a className="download-link" href={`/api/ideas/${chosen.id}/export.md`}><Download size={14}/>{t('idea.export')}</a></div>
      {editing ? <><label className="sr-only" htmlFor="idea-markdown">{t('idea.editorLabel')}</label><textarea id="idea-markdown" className="draft-editor" value={text} onChange={e=>setText(e.target.value)}/><button disabled={busy} onClick={()=>void onSave(chosen.id,text).then(()=>setEditing(false)).catch(()=>{})}><Save size={14}/>{t('idea.saveNew')}</button></> : <pre className="markdown-preview">{tr(chosen.markdown)}</pre>}
    </>}
  </section>
}
