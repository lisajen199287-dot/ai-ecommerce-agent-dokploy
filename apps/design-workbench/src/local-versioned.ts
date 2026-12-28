function ordered(value:unknown):unknown {
  if(Array.isArray(value))return value.map(ordered);
  if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).sort(([a],[b])=>a<b?-1:a>b?1:0).map(([k,v])=>[k,ordered(v)]));
  return value;
}
export const sameDefinition=(a:unknown,b:unknown)=>JSON.stringify(ordered(a))===JSON.stringify(ordered(b));
export type PendingSubmission={body:string;key:string};
export function restorePendingSubmission(raw:string|null):PendingSubmission|null{try{const v=JSON.parse(raw||'null');return v&&typeof v.body==='string'&&v.body.length<=200000&&typeof v.key==='string'&&/^[a-zA-Z0-9-]{1,100}$/.test(v.key)?{body:v.body,key:v.key}:null;}catch{return null;}}
export function pendingSubmission(previous:PendingSubmission|null,body:string,newKey:string):PendingSubmission{return previous?.body===body?previous:{body,key:newKey};}

export function definitionSubmission(previous:PendingSubmission|null,payload:unknown,newKey:string):PendingSubmission {
  if(previous)try{if(sameDefinition(JSON.parse(previous.body),payload))return previous;}catch{}
  return {body:JSON.stringify(payload),key:newKey};
}
