import { computed, reactive, ref } from 'vue'

interface Filters {
  years?: number[]; exclude_years?: number[]; terms?: string; department?: string
  exclude_departments?: string[]; min_cents?: number; max_cents?: number
}
interface Answer {
  reply:string; status:'ok'|'pending'|'error'; filters:Filters; result_id:string|null
  total:number; amount_cents:number; download:string|null
  answer?:{kind:string; metric?:string; scope?:string; current_result?:number; database?:number; total?:number; result_id?:string} | null
  trace:{ model_calls:number; mode:string; tokens:number; window:number; cursor:number; fields:string[]; rules:string[]; nodes:string[]; summary:string; rewritten?:string; action?:string; candidates?:string[]; hyde?:boolean }
}
interface Row {
  id:number; code:string; name:string; year:number; terms:string; department:string; amount_cents:number
}
interface Session {
  sid:string; title:string; draft:string; busy:boolean; pending:boolean
  messages:{text:string; user?:boolean; error?:boolean; url?:string}[]
  result?:Answer; trace?:Answer['trace']; page:number; rows:Row[]; pageError:string
}
export const steps = ['查询2025年的合同','只看30天账期','金额超过10万元','只要销售部']
export const money = (n:number) => (n/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})
export function labels(f:Filters={}) {
  return [f.years?.length && f.years.map(y=>`${y} 年`).join('、'),
    f.exclude_years?.length && `排除 ${f.exclude_years.map(y=>`${y} 年`).join('、')}`,
    f.terms,f.department,
    f.exclude_departments?.length && `排除 ${f.exclude_departments.join('、')}`,
    f.min_cents!=null && `金额 ≥ ¥${money(f.min_cents)}`,
    f.max_cents!=null && `金额 ≤ ¥${money(f.max_cents)}`].filter(Boolean)
}
async function request<T>(path:string, init?:RequestInit):Promise<T> {
  const response=await fetch(path,{signal:AbortSignal.timeout(90000),...init})
  if(!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}
const empty = (sid:string):Session => ({sid,title:'新会话',draft:'',busy:false,pending:false,messages:[],page:1,rows:[],pageError:''})
export function useWorkspace(){
  const sessions=ref<Session[]>([]), selected=ref(''), creating=ref(false), failure=ref('')
  const placeholder=reactive(empty(''))
  const current=computed(()=>sessions.value.find(item=>item.sid===selected.value)??placeholder)
  async function create(){
    if(creating.value) return
    creating.value=true
    failure.value=''
    try {
      const {sid}=await request<{sid:string}>('/api/sessions',{method:'POST'})
      sessions.value.unshift({...empty(sid),title:`新会话 ${sessions.value.length+1}`})
      selected.value=sid
    } catch { failure.value='无法新建会话，请检查服务连接。' }
    finally { creating.value=false }
  }
  async function load(s:Session,page:number){
    if(!s.result?.result_id) return
    s.pageError=''
    s.page=page
    s.rows=[]
    try {
      const params=new URLSearchParams({sid:s.sid,page:String(page)})
      const data=await request<{rows:Row[];total:number}>(`/api/results/${encodeURIComponent(s.result.result_id)}?${params}`)
      s.rows=data.rows
      s.result.total=data.total
    } catch { s.pageError='明细加载失败' }
  }
  async function go(page:number){
    const s=current.value
    if(s.busy) return
    s.busy=true
    try { await load(s,page) } finally { s.busy=false }
  }
  async function send(input?:string){
    const s=current.value, text=(input??s.draft).trim()
    if(!s.sid||!text||s.busy) return
    if(input===undefined) s.draft=''
    if(!s.messages.length) s.title=text.slice(0,24)
    s.busy=true
    s.messages.push({user:true,text})
    try {
      const a=await request<Answer>('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sid:s.sid,text})})
      s.trace=a.trace
      if(a.status!=='error') s.pending=a.status==='pending'
      const link=a.download && new URL(a.download,location.origin)
      const url=link && link.origin===location.origin ? link.href : undefined
      s.messages.push({text:a.reply,error:a.status==='error',url})
      if(a.status!=='ok') return
      if(url && current.value===s){
        try {
          const file=await fetch(url,{signal:AbortSignal.timeout(90000)})
          if(!file.ok) throw new Error('Download failed')
          const disposition=file.headers.get('content-disposition')??''
          const anchor=document.createElement('a')
          anchor.download=disposition.match(/filename="?([^";]+)/i)?.[1] || (/csv/i.test(text+url+file.headers.get('content-type'))?'合同.csv':'合同.xlsx')
          anchor.href=URL.createObjectURL(await file.blob())
          anchor.click()
          setTimeout(()=>URL.revokeObjectURL(anchor.href),60000)
        } catch {
          s.messages.push({text:'自动下载失败，请点击上方下载链接重试。',error:true})
        }
      }
      if(a.result_id || !url){
        s.result=a
        s.rows=[]; s.page=1; s.pageError=''
        await load(s,1)
      }
    } catch {
      s.messages.push({text:'请求失败，请检查连接后重试。',error:true})
      if(!s.draft && input===undefined) s.draft=text
    } finally { s.busy=false }
  }
  return {sessions,selected,creating,failure,current,create,send,go}
}
