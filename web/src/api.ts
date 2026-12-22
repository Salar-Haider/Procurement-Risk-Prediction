export class ApiError extends Error {constructor(public status:number,message:string){super(message)}}
let token='',expired=()=>{}
export function session(value:string,onExpired:()=>void=()=>{}){token=value;expired=onExpired}
export function onSessionExpired(fn:()=>void){expired=fn}
async function request(path:string,opts:RequestInit={}){
  const original=token,headers=new Headers(opts.headers)
  if(original)headers.set('Authorization','Bearer '+original)
  if(opts.body && !headers.has('Content-Type'))headers.set('Content-Type','application/json')
  let res:Response
  try {res=await fetch('/api/v1'+path,{...opts,headers,cache:'no-store'})}
  catch(e){if(e instanceof DOMException&&e.name==='AbortError')throw e;throw new ApiError(0,'Unable to reach the workspace. Check that the local server is running.')}
  if(!res.ok){
    let message='Request failed ('+res.status+').'
    try{const data=await res.json();if(typeof data.detail==='string')message=data.detail;if(Array.isArray(data.errors))message+=' — '+data.errors.slice(0,5).map((e:{location:string[],type:string})=>e.location.join('.')+': '+e.type.replaceAll('_',' ')).join('; ')}catch{}
    if(res.status===401&&original&&original===token)expired()
    throw new ApiError(res.status,message)
  }
  if(original!==token)throw new ApiError(401,'Session changed.')
  return res
}
export async function api<T>(path:string,opts:RequestInit={}):Promise<T>{const r=await request(path,opts);return (r.status===204?undefined:await r.json()) as T}
export const post=<T>(path:string,body:unknown,headers?:HeadersInit)=>api<T>(path,{method:'POST',body:JSON.stringify(body),headers})
export async function download(path:string,filename:string){const r=await request(path);const blob=await r.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
export function query(params:Record<string,string|number|undefined>){const q=new URLSearchParams();Object.entries(params).forEach(([k,v])=>{if(v!==undefined&&v!=='')q.set(k,String(v))});return q.size?'?'+q:''}
export type Role='administrator'|'analyst'|'reviewer'
export type Me={user_id:string,organization_id:string,role:Role,username:string}
export type Supplier={id:string,reference:string,name:string,created_at:string}
export type Order={id:string,supplier_id:string,contract_id:string|null,reference:string,item_description:string,decision_date:string,created_at:string}
export type Contract={id:string,supplier_id:string,reference:string,title:string,original_due_date:string|null}
export type Status='experimental_conditional_estimate'|'insufficient_evidence'
export type Profile=Record<string,string|number|null>
export type HistoryRow={id:string,created_at:string,status:Status,model_version_id:string,order_id:string,order_reference:string,supplier_id:string,supplier_name:string,probability:number|null,days:number|null}
export type Result={status:Status,conditional_definition:string,model_version:Record<string,unknown>,rule_version:string,input:Profile,support:{eligible:boolean,issues:string[],training_context_rows:number,interpretation:string},conditional_after30_probability:number|null,conditional_receipt_duration:{days:number,method:string}|null,probability_explanation:{reference_probability:number,contributions:Record<string,number>}|null,supplier_history:Record<string,unknown>,recommendations:{rule_id:string,priority:string,action:string,rationale:string}[],unavailable:Record<string,string>,limitations:string[]}
export type Assessment={id:string,order_id:string,model_version_id:string,created_at:string,status:Status,input_snapshot:Record<string,unknown>,result:Result}
export type Overview={total:number,scored:number,insufficient:number,average_probability:number|null,suppliers:number,orders:number,contracts:number,distribution:{band:string,count:number}[],months:{month:string,total:number,scored:number,insufficient:number}[],recent:HistoryRow[],timezone:string}
export const percent=(v:number|null|undefined)=>v==null?'—':(v*100).toFixed(1)+'%'
export const days=(v:number|null|undefined)=>v==null?'—':v.toFixed(1)+' d'
export const dateText=(s:string)=>new Date(s).toLocaleDateString(undefined,{year:'numeric',month:'short',day:'numeric',timeZone:'UTC'})
export const num=(n:number)=>n.toLocaleString()
export const label=(s:string)=>s.replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase())
