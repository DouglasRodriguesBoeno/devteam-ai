import {useEffect, useRef, useState} from 'react'
import {FolderOpen, GitBranch, X} from 'lucide-react'
import type {Control, Role} from './state'
import './project.css'

type Preview = {
  root?:string; branch?:string; changes?:string[]; models?:Record<Role,string>
  error?:string; pending?:string; ticket?:string; runId?:string
}
type Props = {run:Control; offline:boolean; select:(body:{path:string}|{ticket:string})=>Promise<Preview>}

export function ProjectBar({run,offline,select}:Props){
  const dialog=useRef<HTMLDialogElement>(null)
  const [path,setPath]=useState('')
  const [preview,setPreview]=useState<Preview>()
  const [busy,setBusy]=useState(false)
  const allowed=run.canSwitch && !run.refreshStale && !offline
  const {project}=run
  useEffect(()=>{if(!allowed) setPreview(undefined)},[allowed])
  function change(value:string){
    setPath(value)
    setPreview(undefined)
  }
  async function request(ticket?:string){
    if(busy || !allowed)return
    setBusy(true)
    try {
      const result=await select(ticket?{ticket}:{path})
      if(result.runId)dialog.current?.close()
      else setPreview(result.pending && ticket ? {...preview,ticket:undefined,pending:result.pending} : result)
    } catch {
      setPreview({error:'Não foi possível confirmar a seleção. Confira o projeto ativo e verifique a pasta novamente.'})
    } finally {setBusy(false)}
  }

  return <div className="project-bar">
    <div className="project-id">
      <GitBranch size={17}/>
      <strong>{project.name}</strong>
      {project.branch && <span>{project.branch}</span>}
      {project.models && <span>{project.models.orchestrator}</span>}
    </div>
    <span className="project-root" title={project.root}>{project.root}</span>
    <button className="open-project" onClick={()=>{change('');dialog.current?.showModal()}}>
      <FolderOpen size={17}/>Abrir projeto
    </button>
    {project.pending && <div role="alert"><strong>Configuração pendente</strong> {project.pending}</div>}
    <dialog ref={dialog} className="project-dialog" aria-labelledby="project-title"
      onCancel={e=>{if(busy)e.preventDefault()}}>
      <section>
        <div className="line"><h2 id="project-title">Abrir projeto</h2>
          <button disabled={busy} aria-label="Fechar" onClick={()=>dialog.current?.close()}><X size={19}/></button>
        </div>
        {!allowed ? <p role="status">Aguarde a confirmação do encerramento do turno, das solicitações e dos agentes antes de trocar de projeto.</p> : <>
          <form onSubmit={e=>{e.preventDefault();void request()}}>
            {!!run.catalog.length && <label>Catálogo local
              <select disabled={busy} value={run.catalog.find(p=>p.path===path)?.path ?? ''}
                onChange={e=>change(e.target.value)}>
                <option value="">Informar outra pasta</option>
                {run.catalog.map(p=><option key={p.id} value={p.path}>{p.id}</option>)}
              </select>
            </label>}
            <label>Pasta local
              <input autoFocus required autoComplete="off" placeholder="C:\dev\meu-projeto"
                value={path} disabled={busy} onChange={e=>change(e.target.value)}/>
            </label>
            <button className="check-project" disabled={!path.trim()||busy}>Verificar pasta</button>
          </form>
          {busy && <p role="status">{preview?.ticket?'Verificando a sessão…':'Consultando Git e Codex…'}</p>}
          {preview?.error && <p role="alert">{preview.error}</p>}
          {preview?.root && <div className="project-details">
            <strong>Raiz do checkout</strong>
            <div>{preview.root}</div>
            <p><GitBranch size={15}/> {preview.branch}</p>
            <details open={!!preview.changes?.length}>
              <summary>Alterações locais ({preview.changes?.length})</summary>
              <pre>{preview.changes?.join('\n')||'Sem alterações detectadas.'}</pre>
            </details>
            {preview.models && <p>Orquestrador · {preview.models.orchestrator}<br/>
              Developer · {preview.models.developer}<br/>QA · {preview.models.qa}</p>}
          </div>}
          {preview?.pending && <div role="alert"><strong>Configuração pendente</strong><p>{preview.pending}</p></div>}
          {preview?.ticket && <>
            <p>Uma nova conversa substituirá a atual. A equipe poderá escrever na raiz acima. O Codex solicitará aprovações conforme a política da sessão.</p>
            <button className="confirm-project" disabled={busy} onClick={()=>request(preview.ticket)}>Confirmar e abrir</button>
          </>}
        </>}
      </section>
    </dialog>
  </div>
}
