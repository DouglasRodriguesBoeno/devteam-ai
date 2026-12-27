export const roles = ['orchestrator','developer','qa'] as const
export type Role = typeof roles[number]
export const labels = { orchestrator:'Orquestrador', developer:'Developer', qa:'QA' }
const types = ['unconfirmed','start','task','action','message','plan','result','completed','failed','interrupted'] as const
type Kind = typeof types[number]
const operations = {
  inProgress:'em andamento', completed:'operação concluída', failed:'falhou',
  interrupted:'operação interrompida', declined:'operação recusada'
}
export type Event = {
  id: string; at: number | null; role: Role; session: string; parent?: string | null
  name?: string | null; type: Kind; text?: string | null; target?: Role; source: string
  status?: keyof typeof operations
}
export const phases = {
  ready:'Pronto para receber uma tarefa', sending:'Enviando…', running:'Em andamento',
  waiting:'Aguardando sua resposta', stopping:'Interrupção solicitada',
  interrupted:'Turno principal interrompido', completed:'Concluída', failed:'Erro na execução',
  uncertain:'Envio não confirmado', disconnected:'Desconectada'
}
export type Question = {
  id:string; header:string; question:string; isOther?:boolean
  options?:{label:string;description:string}[] | null
}
export type RequestItem = {
  id:string; kind:'command'|'file'|'permissions'|'question'; role:string
  context:string; decisions:('accept'|'decline'|'cancel')[]; questions?:Question[]
}
type Snapshot = {runId:string; events:Event[]}
export type Project = {root:string; name:string; branch?:string; pending?:string; models?:Record<Role,string>}
export type Control = Snapshot & {
  project:Project; catalog:{id:string;path:string}[]; canSwitch:boolean
  mode:'control'; phase:keyof typeof phases; version:string; confirmed:string|null
  pending:RequestItem[]; notice?:string; refreshStale?:boolean; canSend:boolean
}
export type Run = (Snapshot & {mode:'demo'|'live'}) | Control

export function canSend(run:Control) {
  return run.canSend && !run.refreshStale && !run.pending.length && ['ready','completed','interrupted','failed'].includes(run.phase)
}
// A task belongs to the receiving thread. Only a root input in control
// mode is the operator's message. The adapter verifies direct child links.
export function participants(e:Event) {
  if (e.type!=='task' || e.target) return {from:e.role,to:e.target}
  if (e.role==='orchestrator' && !e.parent) return {from:'user' as const}
  return {from:e.parent && e.role!=='orchestrator' ? 'orchestrator' as const : 'unknown' as const, to:e.role}
}
export function authorLabel(from:ReturnType<typeof participants>['from'],mode:Run['mode']) {
  if (from==='user') return mode==='control' ? 'Você' : 'Usuário'
  return from==='unknown' ? 'Origem indisponível' : labels[from]
}

export function conversation(events:Event[]) {
  return events.filter(e=>e.role==='orchestrator' && e.text && ['task','message','result'].includes(e.type))
}
export const caption:Record<Kind,string> = {
  unconfirmed:'Início · estado não confirmado', start:'Início', task:'Tarefa', action:'Atividade', plan:'Plano', message:'Mensagem',
  result:'Resposta', completed:'Conclusão', failed:'Falha', interrupted:'Interrupção'
}
const actions:Record<string,string> = {
  commandExecution:'Execução de comando', fileChange:'Alteração de arquivo', webSearch:'Busca na web',
  imageView:'Visualização de imagem', imageGeneration:'Geração de imagem', mcpToolCall:'Chamada MCP',
  dynamicToolCall:'Uso de ferramenta', collabAgentToolCall:'Delegação', started:'Acionou',
  interacted:'Interação com', completed:'Agente concluiu', interrupted:'Agente interrompido',
  wait:'Espera por resposta', sendInput:'Envio de tarefa', sendMessage:'Envio de mensagem',
  followupTask:'Nova tarefa', spawnAgent:'Delegação', closeAgent:'Encerramento de sessão',
  resumeAgent:'Retomada de sessão', interruptAgent:'Interrupção de sessão', listAgents:'Consulta de agentes'
}
export function actionLabel({text,status}:Event) {
  if (!text) return
  const label=Object.hasOwn(actions,text)?actions[text]:text
  if (text==='sendMessage' && status==='completed') return 'Mensagem enviada'
  if (!status || !Object.hasOwn(operations,status)) return label
  return label+' · '+operations[status]
}
export function partialOrder(events:Event[]) {
  return events.some(e=>e.at==null) && events.some(e=>e.session!==events[0].session)
}
export function unique(events:Event[]) {
  const seen = new Set<string>()
  return events.filter(e=>{
    if (!e || !e.id || !e.session || !roles.includes(e.role) || !types.includes(e.type) ||
        (e.target && !roles.includes(e.target)) || seen.has(e.id)) return false
    seen.add(e.id)
    return true
  })
}
export function describe(events:Event[],role:Role) {
  const own = events.filter(e=>e.role===role)
  const last = own.at(-1)
  const current = own.filter(e=>e.session===last?.session)
  const start = current.findLastIndex(e=>e.type==='start'||e.type==='unconfirmed')
  const turn = current.slice(Math.max(0,start))
  const lifecycle = turn.findLast(e=>['unconfirmed','start','completed','failed','interrupted'].includes(e.type))
  const status = lifecycle?.type ?? (last?'observed':'idle')
  const get = (type:Kind)=>turn.findLast(e=>e.type===type)?.text
  const speech = turn.findLast(e=>e.type==='message'||e.type==='result')
  const action = turn.findLast(e=>e.type==='action')
  const result = get('result')
  const verdict = role==='qa' ? result?.match(/^\s*\**(PASS|FAIL|BLOCKED)\b/i)?.[1]?.toUpperCase() : undefined
  const taskEvent = current.findLast(e=>e.type==='task')
  return {last, status, speech, result, verdict, taskEvent, name:current.findLast(e=>e.name)?.name,
    action:action && actionLabel(action), plan:get('plan'), task:taskEvent?.text,
    error:['failed','interrupted'].includes(status)?lifecycle?.text:undefined}
}
export function draftKey(run:Control) {
  return 'draft-'+run.runId
}
export function acceptSnapshot(previous:Run|undefined, next:Run, expected?:string|null) {
  const handoff=!!expected && expected===next?.runId && previous?.mode==='control' && next.mode==='control'
  if (!next?.runId || !['demo','live','control'].includes(next.mode) || !Array.isArray(next.events) ||
    (next.mode==='control' && (!Object.hasOwn(phases,next.phase) || !Array.isArray(next.pending) ||
      !next.project?.root || !next.project.name || !Array.isArray(next.catalog))) ||
    (previous && !handoff && (previous.runId!==next.runId || previous.mode!==next.mode ||
      (previous.mode==='control' && next.mode==='control' && previous.project.root!==next.project.root)))) throw Error('Conexão alterada')
  return {...next, events:unique(next.events)}
}
