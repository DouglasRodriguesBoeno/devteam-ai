import {useEffect, useRef, useState} from 'react'
import {ArrowUpRight, Folder, Maximize2, Minimize2, Send, Square, X} from 'lucide-react'
import {MessageBody} from './messages'
import {draftKey,authorLabel, participants, canSend, conversation, describe, labels, phases, roles} from './state'
import type {Control, RequestItem} from './state'
import './conversation.css'

type Submit = (data:object)=>Promise<number>
const decisions={accept:'Aprovar uma vez',decline:'Recusar',cancel:'Recusar e interromper'}
const kinds={command:'Executar comando',file:'Alterar arquivos',permissions:'Permissões',question:'Pergunta'}
function Review({request,busy,submit}:{request:RequestItem;busy:boolean;submit:Submit}) {
  const [values,setValues]=useState<Record<string,string>>({})
  const [sent,setSent]=useState(false)
  const qs=request.questions??[]
  const answer=async (params:object)=>{
    if(await submit({action:'answer',id:request.id,...params})===204)setSent(true)
  }
  return <section className="review">
    <strong>{kinds[request.kind]} · {roles.find(r=>r===request.role)?labels[request.role as keyof typeof labels]:request.role}</strong>
    <p>{request.context}</p>
    {qs.map(q=><fieldset key={q.id} disabled={busy||sent}>
      <legend>{q.header} · {q.question}</legend>
      {q.options?.map(option=><label key={option.label}>
        <input type="radio" name={q.id} checked={values[q.id]===option.label}
          onChange={()=>setValues({...values,[q.id]:option.label})}/>
        {option.label} — {option.description}
      </label>)}
      {(!q.options?.length||q.isOther) && <input aria-label={q.question} placeholder="Sua resposta" maxLength={2000}
        value={q.options?.some(o=>o.label===values[q.id])?'':values[q.id]??''}
        onChange={e=>setValues({...values,[q.id]:e.target.value})}/>}
    </fieldset>)}
    {request.kind!=='question' && <small>A decisão se aplica à ação acima. A entrega ainda exige sua revisão.</small>}
    <div className="decisions">
      {sent ? 'Resposta enviada' : qs.length ? <button disabled={busy||qs.some(q=>!values[q.id]?.trim())}
        onClick={()=>answer({answers:values})}>Responder</button> :
        request.decisions.map(d=><button key={d} disabled={busy} onClick={()=>answer({decision:d})}>{decisions[d]}</button>)}
    </div>
  </section>
}

function Requests({pending,busy,submit,close,root}:{root:string;pending:RequestItem[];busy:boolean;submit:Submit;close:()=>void}) {
  const ref=useRef<HTMLDialogElement>(null)
  useEffect(()=>{ref.current?.showModal()},[])
  return <dialog ref={ref} onClose={close} aria-label="Solicitações do Codex">
    <section>
      <div className="line"><h2>O Codex aguarda você</h2>
        <button autoFocus onClick={close} aria-label="Fechar"><X size={19}/></button>
      </div>
      <small className="review-root">{root}</small>
      <div className="log">{pending.map(r=><Review key={r.id} request={r} busy={busy} submit={submit}/>)}</div>
    </section>
  </dialog>
}

export function Conversation({run,offline,post}:{run:Control;offline:boolean;post:Submit}) {
  const storage=draftKey(run)
  const [draft,setDraft]=useState(()=>sessionStorage.getItem(storage)??'')
  const [awaiting,setAwaiting]=useState(()=>sessionStorage.getItem(storage+'-id'))
  const [review,setReview]=useState(false)
  const [expanded,setExpanded]=useState(false)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const lock=useRef(false)
  const log=useRef<HTMLDivElement>(null)
  const messages=conversation(run.events)
  const pending=run.pending
  const blocked=offline || run.phase==='disconnected'
  const active=['running','waiting'].includes(run.phase)
  const uncertain=run.phase==='uncertain'
  const canWrite=!blocked && !busy && !awaiting && canSend(run)
  const stopped=run.phase==='interrupted'||run.phase==='stopping'
  const unresolved=roles.slice(1).filter(r=>['start','unconfirmed'].includes(describe(run.events,r).status))
  const status=blocked?'Desconectada':busy&&awaiting?phases.sending:phases[run.phase]

  function change(text:string) {
    setDraft(text)
    if(text)sessionStorage.setItem(storage,text)
    else sessionStorage.removeItem(storage)
  }
  function clearRequest() {
    sessionStorage.removeItem(storage+'-id')
    setAwaiting(null)
  }
  useEffect(()=>{
    if(awaiting && run.confirmed===awaiting){
      clearRequest()
      change('')
      setError('')
    }
  },[run.confirmed,awaiting])
  useEffect(()=>{
    if(!pending.length)setReview(false)
  },[pending.length])
  useEffect(()=>{
    if(log.current)log.current.scrollTop=log.current.scrollHeight
  },[messages.length,expanded])

  async function submit(data:object) {
    if(lock.current||blocked)return 0
    lock.current=true
    setBusy(true)
    setError('')
    try {
      const code=await post(data)
      if(code!==204)setError(code===400?'Dados inválidos ou mensagem muito longa.':
        code===409?'Ação indisponível ou expirada. Confira o estado atualizado.':
        'Resposta não confirmada. Confira a conversa antes de tentar de novo.')
      return code
    } finally {
      lock.current=false
      setBusy(false)
    }
  }
  async function send(){
    if(!canWrite||!draft.trim()||lock.current)return
    const requestId=crypto.randomUUID()
    sessionStorage.setItem(storage+'-id',requestId)
    setAwaiting(requestId)
    const code=await submit({action:'send',requestId,version:run.version,text:draft})
    if([400,403,409,413].includes(code))clearRequest()
  }
  const warning=stopped ? 'Interromper não desfaz alterações. '+
    (unresolved.length?'Confira os agentes ainda ativos ou sem confirmação: '+unresolved.map(r=>labels[r]).join(', '):'Confira o estado de cada agente na lista.') :
    unresolved.length && !active ? 'Há agentes ativos ou sem confirmação. Confira a lista.' : ''
  return <div className={'chat'+(expanded?' expanded':'')}>
    <div className="chat-top">
      <strong title={run.project.root}><Folder size={16}/>{run.project.name}</strong>
      <span role="status" className="phase">{status}</span>
      <button className="expand" aria-label={expanded?'Recolher conversa':'Expandir conversa'} onClick={()=>setExpanded(!expanded)}>
        {expanded?<Minimize2 size={16}/>:<Maximize2 size={16}/>}
      </button>
    </div>
    <div className="transcript" ref={log} role="log" aria-label="Conversa com o Orquestrador">
      {messages.map(m=><div className="chat-message" key={m.id}>
        <b>{authorLabel(participants(m).from,run.mode)}</b>
        <MessageBody text={m.text ?? ''}/>
      </div>)}
    </div>
    {(error||run.notice||warning) && <div className="hint" role="alert">{[error,run.notice,warning].filter(Boolean).join(' ')}</div>}
    {awaiting && !busy && <div className="hint">Aguardando confirmação. Nenhum reenvio automático.
      {!blocked&&!uncertain&&canSend(run)&&<button onClick={()=>{clearRequest();setError('')}}>Conferi o histórico. Liberar rascunho</button>}
    </div>}
    {!!pending.length && <button className="respond" onClick={()=>setReview(true)}>
      Revisar solicitações ({pending.length}) <ArrowUpRight size={16}/></button>}
    <div className="entry-box">
      <textarea aria-label="Mensagem para o Orquestrador" rows={2} maxLength={12000} readOnly={!!awaiting}
        placeholder={active?'Rascunho para o próximo turno…':'Escreva uma tarefa para o Orquestrador…'}
        value={draft} onChange={e=>change(e.target.value)}
        onKeyDown={e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();void send()}}}/>
      <button className="send" disabled={!canWrite||!draft.trim()} onClick={send}><Send size={16}/>Enviar</button>
    </div>
    {(active||run.confirmed||run.phase==='ready') && <div className="chat-bottom">
      <small>{active?'Você pode enviar ao fim deste turno.':run.confirmed?'Mensagem recebida pelo Codex':'Ctrl + Enter para enviar'}</small>
      {active && <button className="interrupt" disabled={busy||blocked}
        onClick={()=>submit({action:'interrupt',version:run.version})}><Square size={11}/>Solicitar interrupção</button>}
    </div>}
    {review && !!pending.length && <Requests root={run.project.root} pending={pending} submit={submit} close={()=>setReview(false)} busy={busy||blocked}/>}
  </div>
}
