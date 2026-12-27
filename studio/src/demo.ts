import type {Event, Role} from './state'

// Fictional replay only. No model or Codex connection.
const events:Event[]=[]
function add(role:Role,type:Event['type'],text?:string,target?:Role) {
  const i=events.length
  events.push({id:'example-'+i,at:new Date(2026,0,1,10,14,i*3).getTime(),
    session:role,role,type,text,target,parent:role==='orchestrator'?null:'orchestrator',
    source:'Demonstração'})
}
const o='orchestrator', d='developer', q='qa'
add(o,'start')
add(o,'task','Melhorar o diagnóstico de erros no registro.')
add(o,'plan','Implementar a mensagem e pedir uma revisão independente.')
add(o,'message','Vamos tornar o erro mais claro.')
add(o,'action','Encaminhou a implementação',d)
add(d,'start')
add(d,'task','Indicar a linha do JSON inválido.')
add(d,'action','Executou os testes do validador')
add(d,'result','Lógica pronta para revisão!',o)
add(d,'completed')
add(o,'action','Solicitou a revisão',q)
add(q,'start')
add(q,'task','Validar as mensagens de erro.')
add(q,'action','Verificou um arquivo com erro')
add(q,'message','Conferindo os diagnósticos…')
export const initial = events.length
add(q,'result','FAIL — Falta indicar a coluna.',o)
add(q,'completed')
add(o,'action','Pediu a correção da coluna',d)
add(d,'start')
add(d,'task','Incluir também a coluna.')
add(d,'result','Coluna incluída. Testes passaram.',o)
add(d,'completed')
add(o,'action','Pediu nova revisão',q)
add(q,'start')
add(q,'result','PASS — Linha e coluna corretas.',o)
add(q,'completed')
add(o,'result','Tudo pronto para sua revisão.')
add(o,'completed')
export const demo=events
