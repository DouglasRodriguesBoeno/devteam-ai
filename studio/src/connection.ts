import {useEffect, useRef, useState} from 'react'
import {acceptSnapshot} from './state'
import type {Run} from './state'

// The launch secret never enters a query string, the DOM or a log.
const fragment = new URLSearchParams(location.hash.slice(1)).get('control')
if (fragment) {
  history.replaceState(null, '', location.pathname)
  sessionStorage.setItem('studio-key',fragment)
}
const key=sessionStorage.getItem('studio-key')
const headers:Record<string,string>=key ? {'X-Studio-Key':key} : {}

export function useConnection() {
  const [run,setRun]=useState<Run>()
  const [offline,setOffline]=useState(false)
  const [locked,setLocked]=useState(false)
  const [changed,setChanged]=useState(false)
  const expected=useRef<string | null>(null)
  const refresh=useRef(()=>{})
  useEffect(()=>{
    let stop=false, previous:Run|undefined, timer:number, polling=false, again=false
    async function poll() {
      if(stop) return
      if(polling){again=true;return}
      polling=true
      clearTimeout(timer)
      try {
        const res=await fetch('/api/state',{headers,cache:'no-store',signal:AbortSignal.timeout(15000)})
        if(stop) return
        setLocked(res.status===403)
        if(!res.ok) throw Error()
        const data = await res.json()
        if(stop) return
        if(previous?.mode==='control' && previous.runId!==data.runId && data.runId!==expected.current){
          setChanged(true)
          throw Error('Projeto alterado')
        }
        const switched=expected.current===data.runId
        const next=acceptSnapshot(previous,data,expected.current)
        if(switched){
          expected.current=null
          setChanged(false)
        }
        if(stop) return
        previous=next
        setRun(next)
        setOffline(false)
      } catch {if(!stop) setOffline(true)}
      finally {
        polling=false
        if(!stop && previous?.mode!=='demo'){
          timer=window.setTimeout(poll,again?0:previous?.mode==='control'?1000:2500)
          again=false
        }
      }
    }
    refresh.current=()=>{void poll()}
    void poll()
    return ()=>{stop=true;clearTimeout(timer)}
  },[])
  async function post(body:object) {
    if(!key || run?.mode!=='control' || offline) return 403
    try {
      const res=await fetch('/api/control',{method:'POST',headers:{...headers,'Content-Type':'application/json'},
        body:JSON.stringify({...body,runId:run.runId}),signal:AbortSignal.timeout(30000),redirect:'error'})
      return res.status
    } catch {return 0}
    finally {refresh.current()}
  }
  async function project(selection:{path:string}|{ticket:string}){
    if(!key || run?.mode!=='control'|| offline) throw Error()
    const res=await fetch('/api/project',{method:'POST',headers:{...headers,'Content-Type':'application/json'},
      body:JSON.stringify({...selection,runId:run.runId,version:run.version}),redirect:'error',
      signal:AbortSignal.timeout(45000)})
    if(!res.ok) throw Error()
    const result=await res.json()
    if(result.runId){
      expected.current=result.runId
      setOffline(true)
      refresh.current()
    }
    return result
  }
  return {run,offline,locked,changed,post,project}
}
