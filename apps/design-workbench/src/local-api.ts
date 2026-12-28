import { account } from './identity.ts';
export type Version = { id: string; revision: number; sha256: string };
export type Session = { token: string; mode: string; workspaces: { id: string; name: string; org: string }[] };
export type Cell = { state: string; value: string | null; type: string; derivation?: string };
export type DataRecord = { record_id: string; cells: { field_id: string; cell: Cell }[] };
export type Field = { id: string; label: string; type: string };
export type Snapshot = { state?:string;version: Version; name: string; kind: string; base_kind?: string; fields: Field[]; quality_artifact: { version: Version }; accepted_count: { value: number }; mapping_version: Version; provenance: { rule_version: Version | null; inputs: { origin: string }[] } };
export type Summary = Pick<Snapshot, 'version' | 'name' | 'kind' | 'accepted_count'>;
export type Job = { id: string; operation_id: string; state: string; revision: number; created_at: string; retry_of: string | null; cancel_requested?: boolean; problems: { detail: string }[] };
export type Page<T> = { items: T[]; page: { next_cursor: string | null; has_more: boolean } };
export type CurrentSource = { source_version: Version; stored_origin: string; current_origin: string; corrected: boolean };
export type Connection = { id: string; revision: number; phase: string; last_success_at: string | null; granted_scopes: string[]; external_account: { account_id: string }; capabilities: { name: string; evidence: { version: Version } | null; verified_at: string | null }[] };
export type ShopifyState = { enabled: boolean; connection: Connection | null; active_job: Job | null; latest_job: Job | null; latest_dataset: { version: Version; count: number; name: string; observed_at: string } | null; profile: ({ mapping_version: Version; account: { account_id: string } } & Record<string, unknown>) | null };

export function mergeShopifyState(previous: ShopifyState | null, next: ShopifyState): ShopifyState {
  if (previous?.connection?.id === next.connection?.id) {
    if ((previous?.connection?.revision || 0) > (next.connection?.revision || 0)) return previous!;
    if (previous?.latest_job?.id === next.latest_job?.id && (previous?.latest_job?.revision || 0) > (next.latest_job?.revision || 0)) return previous!;
    if (previous?.latest_job && next.latest_job && previous.latest_job.created_at > next.latest_job.created_at) return previous;
  }
  return next;
}
export type RuleControl = { operation: string; fill: string; imputation?:'none'|'constant'|'median'|'forward_fill'; reference_snapshot?:Version;partition_fields?:string[];order_field?:string;maximum_gap_seconds?:string };
export type Quality = { input_count: number; output_count: number; rejected_count: number; merged_count: number;upstream_partial?:boolean;source_snapshots?:{version:Version;name:string;state:string;input_count:{value:number};accepted_count:{value:number};rejected_count:{value:number}}[]; rows: { record_id: string; disposition: string; reasons: string[];source_version?:Version;source_record_id?:string;source_position?:string; before: DataRecord['cells']; after: DataRecord['cells'];imputations?:{field_id:string;method:string;state:string;reason?:string;reference_snapshot?:Version;known_count?:number;donor_record_ids?:string[];donor_time?:string;target_time?:string;maximum_gap_seconds?:number}[] }[] };

export function mergePages<T>(first: T[], tail: T[], key: (item: T) => string): T[] {
  const seen = new Set(first.map(key));
  return [...first, ...tail.filter(item => !seen.has(key(item)))];
}

export function mergeJobPages(first: Job[], tail: Job[]): Job[] {
  const previous = new Map(tail.map(job => [job.id, job]));
  return mergePages(first, tail, job => job.id).map(job => {
    const old = previous.get(job.id);
    return old && old.revision > job.revision ? old : job;
  });
}

export async function refreshLoadedJobs(path: string, token: string, loaded: Job[], first: Job[]): Promise<Job[]> {
  const head = new Set(first.map(job => job.id));
  const active = loaded.filter(job => ['queued', 'running'].includes(job.state) && !head.has(job.id)).map(job => job.id);
  const pages: Promise<Page<Job>>[] = [];
  for (let offset = 0; offset < active.length; offset += 100) {
    pages.push(localRequest<Page<Job>>(path + '?ids=' + encodeURIComponent(active.slice(offset, offset + 100).join(',')), token));
  }
  const refreshed = await Promise.all(pages);
  return mergeJobPages([...first, ...refreshed.flatMap(page => page.items)], loaded);
}

export async function localRequest<T>(path: string, token = '', options: RequestInit = {}): Promise<T> {
  const response = await fetch('./__aiec' + path, { ...options, headers: { 'X-AIEC-Local': '1',
    ...(account ? { 'X-AIEC-Member':account.member } : {}),
    ...(token ? { Authorization: 'Bearer ' + token } : {}), ...options.headers } });
  let data;
  try { data = await response.json(); } catch { throw new Error('本地服务未连接，输入已保留。'); }
  if (!response.ok) throw Object.assign(new Error(data.detail || '请求未完成，请刷新任务状态后重试。'),{status:response.status,code:data.code});
  return data.data ?? data;
}

export async function command<T>(path: string, token: string, value: unknown, method: 'POST' | 'PUT' = 'POST', submissionKey?: string): Promise<T> {
  const text = JSON.stringify(value);
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(path + text)));
  const key = Array.from(bytes).map(v => v.toString(16).padStart(2, '0')).join('');
    return localRequest<T>(path, token, { method, headers: { 'Content-Type': 'application/json', 'Idempotency-Key': submissionKey || key }, body: text });
}

export function defaultControl(field: Field): RuleControl {
  if (field.type !== 'text') return { operation: '', fill: '' };
  const label = field.label.toLowerCase();
  return { operation: ['unit_price', 'price'].includes(label) ? 'parse_decimal' : label === 'currency' ? 'uppercase' : label === 'status' ? 'casefold' : 'trim', fill: '' };
}

export const fixedVersionKey=(version:Version)=>version.id+':'+version.revision+':'+version.sha256;
export function standardizationReferences(summaries:Summary[],selected?:Version):{version:Version;name:string}[]{
  const options=summaries.filter(s=>s.kind==='standardized').map(s=>({version:s.version,name:s.name}));
  if(selected&&!options.some(o=>fixedVersionKey(o.version)===fixedVersionKey(selected)))options.unshift({version:selected,name:'先前固定参考（名称尚未载入）'});
  return options;
}

export function standardizationDefinition(fields: Field[], controls: Record<string, RuleControl>, identityFields: string[]) {
  const imputations:unknown[]=[];
  for(const field of fields){
    const control=controls[field.id];if(!control||field.type==='identifier')continue;
    const method=control.imputation??(control.fill!==''?'constant':'none');
    if(method==='constant'){
      if(control.fill==='')throw new Error(field.label+'：请填写常量，或选择保持未知。');
      const type=control.operation==='parse_decimal'?'decimal':control.operation==='parse_timestamp'?'timestamp':field.type;
      imputations.push({method,field_id:field.id,value:{type,value:control.fill}});
    }else if(method==='median'){
      if(!control.reference_snapshot)throw new Error(field.label+'：请选择固定的参考标准化快照。');
      imputations.push({method,field_id:field.id,reference_snapshot:control.reference_snapshot});
    }else if(method==='forward_fill'){
      const gap=control.maximum_gap_seconds||'';
      if(!control.partition_fields?.length||!control.order_field||!/^[1-9]\d{0,7}$/.test(gap)||Number(gap)>31536000)throw new Error(field.label+'：前向填补需分区、时间字段及1至31536000秒的最大间隔。');
      imputations.push({method,field_id:field.id,partition_fields:control.partition_fields,order_field:control.order_field,maximum_gap_seconds:Number(gap)});
    }
  }
  return { kind: 'standardization', duplicate_keys: [...identityFields],
    duplicate_mode: 'merge_exact', transformations: fields.filter(f => controls[f.id]?.operation).map(f => ({ field_id: f.id, operation: controls[f.id].operation })),
    imputations,
    unresolved_missing: 'retain_unknown' };
}

export function restoreStandardizationControls(raw:string|null):Record<string,RuleControl>|null{
  try{if(!raw||raw.length>200000)return null;const v=JSON.parse(raw);if(!v||typeof v!=='object'||Array.isArray(v))return null;const result:Record<string,RuleControl>=Object.create(null);
    for(const [id,c] of Object.entries(v) as [string,RuleControl][]){if(id.length>100||!c||typeof c!=='object'||!['','trim','uppercase','casefold','parse_decimal','parse_timestamp'].includes(c.operation)||typeof c.fill!=='string'||c.fill.length>10000)return null;
      if(c.imputation!==undefined&&!['none','constant','median','forward_fill'].includes(c.imputation))return null;
      if(c.reference_snapshot&&(!/^[a-f0-9-]{36}$/.test(c.reference_snapshot.id)||!Number.isInteger(c.reference_snapshot.revision)||!/^[a-f0-9]{64}$/.test(c.reference_snapshot.sha256)))return null;
      if(c.partition_fields&&(!Array.isArray(c.partition_fields)||c.partition_fields.length>20||c.partition_fields.some(f=>typeof f!=='string'||f.length>100)))return null;
      if(c.order_field!==undefined&&(typeof c.order_field!=='string'||c.order_field.length>100)||c.maximum_gap_seconds!==undefined&&(typeof c.maximum_gap_seconds!=='string'||c.maximum_gap_seconds.length>8))return null;
      result[id]={operation:c.operation,fill:c.fill,...(c.imputation!==undefined?{imputation:c.imputation}:{}),...(c.reference_snapshot?{reference_snapshot:c.reference_snapshot}:{}),...(c.partition_fields?{partition_fields:c.partition_fields}:{}),...(c.order_field!==undefined?{order_field:c.order_field}:{}),...(c.maximum_gap_seconds!==undefined?{maximum_gap_seconds:c.maximum_gap_seconds}:{})};
    }return result;
  }catch{return null;}
}
