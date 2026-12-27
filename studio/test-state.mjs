import test from 'node:test'
import assert from 'node:assert/strict'
import {draftKey,authorLabel,participants,canSend,conversation,acceptSnapshot,actionLabel,describe,partialOrder,unique} from './src/state.ts'
import {demo} from './src/demo.ts'
const live={mode:'live',runId:'a',events:[]}

test('history and last action agree without treating attempts as delivery',()=>{
  const send={...demo[0],type:'action',text:'sendMessage',source:'item/collabAgentToolCall'}
  for (const [status,label] of [
    ['failed','Envio de mensagem · falhou'],
    ['interrupted','Envio de mensagem · operação interrompida'],
    ['inProgress','Envio de mensagem · em andamento'],
    ['completed','Mensagem enviada'],
    [undefined,'Envio de mensagem']
  ]) {
    const event={...send,status}
    assert.equal(actionLabel(event),label)
    assert.equal(describe([event],'orchestrator').action,label)
  }
  assert.equal(actionLabel({...send,text:'commandExecution',status:'declined'}),
    'Execução de comando · operação recusada')
})
test('warns about missing times across sessions and keeps the adapter order',()=>{
  const events=[demo[0],{...demo[15],at:null},demo[17]]
  assert.equal(partialOrder(events),true)
  assert.equal(partialOrder([events[1]]),false)
  assert.equal(partialOrder(demo),false)
  assert.deepEqual(acceptSnapshot(undefined,{...live,events}).events,events)
})

test('drops duplicates, unknown events and unrelated roles',()=>{
  const first=demo[0]
  assert.deepEqual(unique([first,first,{...first,id:'b',type:'reasoning'},
    {...first,id:'c',role:'other'}]),[first])
})
test('QA verdict and execution status remain independent',()=>{
  const qa=describe(demo.slice(0,17),'qa')
  assert.equal(qa.status,'completed')
  assert.equal(qa.verdict,'FAIL')
  assert.equal(describe(demo,'qa').verdict,'PASS')
  assert.equal(describe(demo.slice(0,24),'qa').verdict,undefined)
})
test('configured roles, handoffs and failed turns are distinct',()=>{
  assert.equal(describe([{...demo[0],type:'unconfirmed'}],'orchestrator').status,'unconfirmed')
  assert.equal(describe(demo.slice(0,3),'developer').status,'idle')
  assert.equal(describe(demo.slice(0,5),'developer').status,'idle')
  assert.equal(describe(demo.slice(0,6),'developer').status,'start')
  assert.equal(describe([{...demo[0],type:'failed'}],'orchestrator').status,'failed')
  assert.equal(describe([{...demo[0],type:'interrupted'}],'orchestrator').status,'interrupted')
  assert.deepEqual(demo.slice(15,18).filter(e=>e.target).map(e=>e.target),['orchestrator','developer'])
})
test('rejects demo substitution, run changes and malformed snapshots without mutating previous data',()=>{
  const previous=acceptSnapshot(undefined,live)
  for(const invalid of [null,{...live,mode:'demo'}, {...live,runId:'b'}, {...live,events:null}]){
    assert.throws(()=>acceptSnapshot(previous,invalid))
  }
  assert.deepEqual(previous,live)
})

test('controlled session stays isolated and permits sends only between turns',()=>{
  const run={...live,mode:'control',project:{name:'A',root:'/a'},catalog:[],phase:'ready',pending:[],version:'first',confirmed:null,canSend:true}
  assert.equal(canSend({...run,phase:'interrupted',canSend:false}),false)
  assert.equal(canSend({...run,phase:'completed',refreshStale:true}),false)
  assert.equal(acceptSnapshot(undefined,run).mode,'control')
  assert.throws(()=>acceptSnapshot(run,live))
  assert.throws(()=>acceptSnapshot(live,run))
  assert.throws(()=>acceptSnapshot(run,{...run,phase:'unknown'}))
  for (const phase of ['ready','completed','interrupted','failed'])
    assert.equal(canSend({...run,phase}),true)
  for (const phase of ['sending','stopping','running','waiting','uncertain','disconnected'])
    assert.equal(canSend({...run,phase}),false)
  assert.equal(canSend({...run,pending:[{}]}),false)
})
test('switching requires the confirmed run, isolates drafts and rejects stale roots',()=>{
  const a={...live,mode:'control',phase:'ready',project:{name:'A',root:'/a'},catalog:[],
           events:[demo[0]],pending:[{id:'old'}]}
  const b={...a,runId:'b',project:{name:'B',root:'/b'},events:[],pending:[]}
  assert.throws(()=>acceptSnapshot(a,b))
  assert.throws(()=>acceptSnapshot(a,b,'other'))
  assert.throws(()=>acceptSnapshot(a,{...b,runId:a.runId}))
  const next=acceptSnapshot(a,b,b.runId)
  assert.deepEqual(next.events,[])
  assert.deepEqual(next.pending,[])
  const drafts=new Map([[draftKey(a),'only A']])
  assert.equal(drafts.get(draftKey(next)),undefined)
  assert.equal(drafts.get(draftKey(a)),'only A')
})

test('conversation contains only the public user and main agent exchange',()=>{
  const lines=conversation(demo)
  assert.deepEqual(lines.map(e=>e.type),['task','message','result'])
  assert.ok(lines.every(e=>e.role==='orchestrator'))
})

test('root user, child input and agent replies keep distinct authors and recipients',()=>{
  const task={...demo[1],source:'item/userMessage'}
  const author=participants(task).from
  assert.equal(authorLabel(author,'control'),'Você')
  assert.equal(authorLabel(author,'live'),'Usuário')
  for (const role of ['developer','qa']) {
    const child={...task,role,parent:'orchestrator',session:role}
    assert.deepEqual(participants(child),{from:'orchestrator',to:role})
    assert.equal(participants({...child,parent:null}).from,'unknown')
    const reply={...child,type:'result',target:'orchestrator'}
    assert.deepEqual(participants(reply),{from:role,to:'orchestrator'})
    assert.deepEqual(conversation([task,child,reply]),[task])
  }
  assert.equal(participants({...task,type:'message'}).from,'orchestrator')
  assert.deepEqual(participants({...task,type:'action',role:'qa',target:'developer'}),{from:'qa',to:'developer'})
})
