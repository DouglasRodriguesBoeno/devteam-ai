import {useEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Activity, ArrowRight, BookOpen, Check, ChevronDown, Clock3, History, ListChecks, MessageSquareText, Pause, Play, Radio, RotateCcw, TriangleAlert, Unplug, X} from 'lucide-react'
import '@fontsource-variable/nunito-sans'
import {Avatar, Desk, Room} from './art'
import {demo, initial} from './demo'
import {MessageBody, preview} from './messages'
import {authorLabel, participants, acceptSnapshot, actionLabel, caption, describe, labels, partialOrder, roles} from './state'
import type {Role, Event, Run} from './state'
import './style.css'
import {useConnection} from './connection'
import {Conversation} from './Conversation'
import {ProjectBar} from './ProjectBar'

const missing='Indisponível'
const statuses: Record<string,string> = {unconfirmed:'Estado não confirmado',idle:'Ainda não acionado', observed:'Sessão observada',start:'Em andamento',completed:'Concluído',failed:'Falha',interrupted:'Interrompido'}
function time(at?:number|null) {
  return at==null ? missing : new Date(at).toLocaleTimeString('pt-BR')
}
function Logo(){
  return <svg width="38" height="38" viewBox="0 0 38 38" aria-hidden>
    <path fill="#7be8c8" d="M2 10 19 1l17 9-17 9z"/>
    <path fill="#37bca8" d="M2 13l15 8v16L2 29z"/>
    <path fill="#b7f7df" d="m21 21 15-8v16l-15 8z"/>
    <path fill="#123641" d="M12 10l7-4 7 4-7 4zM7 21l5 3v6l-5-3zm19 3 5-3v6l-5 3z"/>
  </svg>
}
type Info=ReturnType<typeof describe>
function Character({role, info, selected, select, offline}:{role:Role;info:Info;selected:boolean;select:()=>void;offline:boolean}){
  const text=preview(info.speech?.text || '',56)
  return <button className={'station '+role} data-role={role} aria-label={'Ver '+labels[role]} aria-pressed={selected} onClick={select}>
    <span className="chair"/>
    <span className="sprite" key={offline ? 'offline':info.last?.id} data-active={!!info.last && !offline}><Avatar role={role}/></span>
    <span className="desk"><Desk role={role}/></span>
    <span className="tag"><i/>{labels[role]}</span>
    {text && <span className="bubble" key={info.speech?.id}><span>{text}</span></span>}
  </button>
}

function AgentRow({role,info,selected,select,offline,mode}:{mode:Run['mode'];role:Role;info:Info;selected:boolean;select:()=>void;offline:boolean}){
  const {last,status,task,plan,result,verdict,speech,error,name}=info
  const sender=info.taskEvent && authorLabel(participants(info.taskEvent).from,mode)
  const summary = speech?.text ? preview(speech.text,140) :
    task ? (sender ? sender+' · ' : '')+preview(task,124) : info.action
  const detail:[string,string|null|undefined][]=[['Tarefa',task],['Última ação',info.action],['Mensagem pública',speech?.text],
    ['Plano comunicado',plan],['Resultado',result],['Parecer',verdict],['Bloqueio',error],['Última atualização',time(last?.at)],
    ['Sessão',last?.session],['Sessão principal',last?.parent]]
  return <article className={'card '+role} data-selected={selected}>
    <button onClick={select} aria-expanded={selected} aria-controls={'detail-'+role}>
      <span className="avatar"><Avatar role={role}/></span>
      <span className="who"><strong>{labels[role]}</strong>
        <span className={'status '+status}>{status==='completed'?<Check size={13}/>:<i/>}{statuses[status]}</span>
      </span>
      <ChevronDown size={17} className="chev"/>
      {last && <span className="brief">
        <span className="summary">{summary || caption[last.type]}</span>
        <span className="meta"><Clock3 size={13}/>{time(last.at)}{name && <span>· {name}</span>}
        {verdict && <b data-verdict={verdict}>{verdict}</b>}</span>
      </span>}
    </button>
    <dl id={'detail-'+role} hidden={!selected}>
      {offline && <dt>Último registro conhecido</dt>}
      {detail.filter(([key])=>!(key==='Parecer' && role!=='qa') && !(key==='Sessão principal' && role==='orchestrator')).map(([key,value])=>
        <div key={key}><dt>{key}{key==='Tarefa' && sender ? ' · '+sender : ''}</dt>
          <dd>{value && ['Tarefa','Mensagem pública','Plano comunicado','Resultado','Bloqueio'].includes(key)
            ? <MessageBody text={value}/> : value || missing}</dd>
        </div>)}
    </dl>
  </article>
}
function Journal({events,mode,close,view}:{events:Event[];mode:Run['mode'];close:()=>void;view:'history'|'tasks'}){
  const ref=useRef<HTMLDialogElement>(null)
  const [filter,setFilter]=useState('all')
  useEffect(()=>{ref.current?.showModal()},[])
  const records=events.filter(e=>view==='history'||['plan','task','result','failed'].includes(e.type))
    .map(e=>({e,...participants(e)}))
    .filter(({from,to})=>filter==='all'||from===filter||to===filter)
  return <dialog ref={ref} onClose={close} onClick={e=>{if(e.target===e.currentTarget)ref.current?.close()}} aria-labelledby="journal">
    <section>
      <div className="line"><h2 id="journal">{view==='history'?'Histórico da sessão':'Tarefas e resultados'}</h2>
        <button aria-label="Fechar" onClick={()=>ref.current?.close()}><X size={20}/></button></div>
      <select aria-label="Filtrar por papel" value={filter} onChange={e=>setFilter(e.target.value)}>
        <option value="all">Todos os participantes</option>
        <option value="user">{authorLabel('user',mode)}</option>
        {roles.map(r=><option value={r} key={r}>{labels[r]}</option>)}
      </select>
      {partialOrder(events) && <small>Alguns registros estão sem horário. A ordem exata entre sessões é incerta.</small>}
      <div className="log">{!records.length && <p>Sem registros disponíveis.</p>}
        {records.reverse().map(({e,from,to})=><div key={e.id} className={'entry '+from}>
          <div className="entry-heading"><i/>{authorLabel(from,mode)}
            {to && <><ArrowRight size={14} aria-label="para"/>{labels[to]}</>}<time>{time(e.at)}</time>
          </div>
          <small>{caption[e.type]} · {e.source}</small>
          {e.text && (e.type==='action'?<p>{actionLabel(e)}</p>:<MessageBody text={e.text}/>)}
        </div>)}
      </div>
    </section></dialog>
}
function App(){
  const {run,offline,locked,changed,post,project}=useConnection()
  const control=run?.mode==='control'
  const disconnected=offline||(control && run.phase==='disconnected')
  const activityUnconfirmed=control && run.refreshStale===true && !disconnected
  const stale=disconnected||activityUnconfirmed
  const [selected,setSelected]=useState<Role>()
  const [view,setView]=useState<'history'|'tasks'>()
  const [count,setCount]=useState(initial)
  const [playing,setPlaying]=useState(false)
  const example=run?.mode==='demo'
  const events=example?demo.slice(0,count):run?.events??[]
  const team=roles.map(role=>({role,info:describe(events,role)}))
  useEffect(()=>{
    if(!playing) return
    if(count===demo.length){setPlaying(false);return}
    const timer=setTimeout(()=>setCount(count+1),1400)
    return ()=>clearTimeout(timer)
  },[playing,count])
  function select(r:Role){
    setSelected(selected===r?undefined:r)
    if(selected!==r) requestAnimationFrame(()=>document.querySelector('.card.'+r)?.scrollIntoView({block:'nearest',behavior:'smooth'}))
  }
  return <>
    <header><Logo/><h1>DevTeam AI <span>Studio</span></h1>
      <span className={'mode '+(example?'example':stale?'lost':'')}><i/>{example?'Demonstração':disconnected?'Sem conexão':activityUnconfirmed?'Atualização pendente':control?'Controle local':run?'Sessão real · Leitura':'Conectando…'}</span>
      <button className="history" onClick={()=>setView('history')} aria-label="Histórico"><History size={18}/><span>Histórico</span></button>
    </header>
    {control && <ProjectBar key={run.runId} run={run} offline={offline} select={project}/>}
    {changed ? <div className="alert" role="alert">O projeto mudou em outra aba. Recarregue para ver o projeto atual.</div> : locked ? <div className="alert" role="alert">Abra o link de controle completo mostrado no PowerShell.</div> : offline && <div className="alert" role="alert"><Unplug size={18}/>{run?'Conexão perdida. Exibindo os últimos dados conhecidos.':'Sessão indisponível. Confira o ID, o projeto e o servidor.'} Tentando reconectar…</div>}
    <main className={stale?'stale':''}>
      <section className={control?'office workspace':'office'} aria-label="Escritório">
        <div className="stage">
        <div className="scene">
          <Room/>
          <button className="object books" aria-label="Abrir histórico" title="Histórico" onClick={()=>setView('history')}><BookOpen/></button>
          <button className="object board" aria-label="Abrir tarefas e resultados" title="Tarefas e resultados" onClick={()=>setView('tasks')}><ListChecks/></button>
          {team.map(t=><Character {...t} key={t.role} selected={selected===t.role} select={()=>select(t.role)} offline={stale}/>)}
        </div>
        </div>
        {control ? <Conversation key={run.runId} run={run} offline={offline} post={post}/> : <div className="controls">
          {example ? <>
            <button aria-label="Reiniciar" title="Reiniciar" onClick={()=>{setCount(0);setPlaying(true)}}><RotateCcw size={17}/></button>
            <button className="play" onClick={()=>{if(count===demo.length)setCount(0);setPlaying(!playing)}}>{playing?<Pause size={15}/>:<Play size={15}/>}{playing?'Pausar':'Reproduzir'}</button>
            <input aria-label="Evento da demonstração" type="range" value={count} min={0} max={demo.length} onChange={e=>{setPlaying(false);setCount(+e.target.value)}}/>
            <span>{count} / {demo.length}</span>
          </>:<>{offline?<TriangleAlert size={17}/>:<Radio size={17}/>}<span>{offline?'Última leitura':run?'Codex · '+run.runId.slice(0,8):'Aguardando sessão'}</span></>}
          <button aria-label="Tarefas e resultados" title="Tarefas e resultados" onClick={()=>setView('tasks')}><ListChecks size={19}/></button>
        </div>}
      </section>
      <aside><h2><Activity size={21}/>Atividade dos agentes</h2>
        {(!run && offline) ? <p>Dados indisponíveis.</p> : !run ? <p>Conectando ao Studio…</p> :
          team.map(t=><AgentRow mode={run.mode} {...t} key={t.role} offline={stale} selected={selected===t.role} select={()=>select(t.role)}/>)}
        <button className="see" onClick={()=>setView('history')}><MessageSquareText size={16}/>Ver histórico completo<ArrowRight size={16}/></button>
      </aside>
    </main>
    {view && <Journal events={events} mode={run?.mode??'live'} view={view} close={()=>setView(undefined)}/>}
  </>
}
createRoot(document.getElementById('root')!).render(<App/>)
