import { parseCsv } from './data-preparation.ts';
import { audienceSnapshotCurrent, type AudienceSource, type AudienceVersion, type SampleProfile } from './audience-model.ts';
import type { LookalikeState, ExpansionDraft } from './lookalike-state.ts';
export const expansionAlgorithm = 'demo-pairwise-weighted-mean-v1';
export type SeedRow = { number: number; line: number; raw: string; id: string; status: 'ready' | 'duplicate' | 'rejected'; reason: string };
export type SeedPreview = { key: string; poolKey: string; rows: SeedRow[]; ids: string[]; exclusionIds: string[]; duplicates: number; rejected: number; rawText: string; origin: string };
export type SeedVersion = { id: string; version: number; name: string; at: string; preview: SeedPreview };
export type FeaturePart = { seedId: string; feature: keyof ExpansionDraft['weights']; score: number | null; weight: number; reason: string };
export type ExpansionRow = { person: SampleProfile; status: 'seed' | 'invalid' | 'missing' | 'below' | 'consent' | 'limited' | 'eligible'; score: number | null; parts: FeaturePart[]; reasons: string[]; variants: SampleProfile[] };
export type ExpansionRun = { id: string; version: number; at: string; contextKey: string; seed: SeedVersion; pool: AudienceSource; draft: ExpansionDraft; algorithm: string; excludeSeeds: true; rows: ExpansionRow[]; exactDuplicates: number };
export type ExpansionJob = { id: string; contextKey: string; pool: AudienceSource; seed: SeedVersion; draft: ExpansionDraft; status: 'failed' | 'ready'; runId: string | null; attempts: { id: string; at: string; status: 'failed' | 'ready'; reason: string }[] };
export type ExpansionEvaluation = { id: string; runId: string; version: number; at: string; labels: Record<string, boolean>; covered: number; total: number; truePositive: number; falsePositive: number; falseNegative: number; trueNegative: number; precision: number | null; recall: number | null; complete: boolean };
export const poolKey = (pool: AudienceSource) => JSON.stringify(pool);
const virtualId = (id: string) => /^DEMO-[A-Z0-9-]{1,40}$/.test(id);
function poolGroups(pool: AudienceSource) {
  const groups = new Map<string, SampleProfile[]>();
  for (const row of pool.profiles) groups.set(row.id, [...(groups.get(row.id) || []), row]);
  return [...groups.entries()].map(([id, rows]) => ({ id, variants: [...new Map(rows.map(row => [JSON.stringify(row), row])).values()], duplicates: rows.length - new Set(rows.map(row => JSON.stringify(row))).size }));
}
export const poolAllowed = (state: LookalikeState, sourceCurrent: boolean) => state.access === 'allowed' && sourceCurrent && (state.poolMode !== 'fixture' || state.poolVersion === state.latestPoolVersion);
export const seedPreviewKey = (state: LookalikeState, pool: AudienceSource) => JSON.stringify({ text: state.seedText, origin: state.seedOrigin, pool: poolKey(pool) });
export function confirmExpansionPool(state: LookalikeState, pool: AudienceSource, sourceCurrent: boolean, ack: boolean) {
  if (!poolAllowed(state, sourceCurrent) || !ack || !pool.profiles.length || pool.profiles.length > 1000 || !pool.version) return { state, error: '先选择可用的虚构候选来源，并核对身份范围、版本和用途。' };
  return { state: { ...state, poolConfirmedKey: poolKey(pool) }, error: null };
}
export function previewSeed(state: LookalikeState, pool: AudienceSource, sourceCurrent: boolean) {
  if (!poolAllowed(state, sourceCurrent) || state.poolConfirmedKey !== poolKey(pool)) return { state, error: '先核对当前可用候选池；旧来源确认不能沿用。' };
  const parsed = parseCsv(state.seedText);
  if (!parsed.document) return { state, error: parsed.error };
  if (parsed.document.headers.length !== 1 || parsed.document.headers[0] !== 'consumer_id') return { state, error: '只接收consumer_id单列CSV和虚构DEMO标识；请移除其他字段。' };
  const seen = new Set<string>(), groups = poolGroups(pool), exclusionIds: string[] = [];
  const rows: SeedRow[] = parsed.document.records.map(row => {
    const raw = row.cells[0], id = raw.trim(), base = { number: row.number, line: row.startLine, raw, id };
    if (!virtualId(id)) return { ...base, status: 'rejected', reason: '需为区分大小写的虚构DEMO标识，不能接收真实个人标识' };
    exclusionIds.push(id);
    if (seen.has(id)) return { ...base, status: 'duplicate', reason: '同ID已出现，保留首行核对结果，不重复建种子' };
    seen.add(id);
    const group = groups.find(item => item.id === id);
    if (!group) return { ...base, status: 'rejected', reason: '当前候选来源没有该ID，不能猜测或跨来源补齐事实' };
    if (group.variants.length !== 1) return { ...base, status: 'rejected', reason: '池内同ID事实冲突，所有版本隔离' };
    if (group.variants[0].advertisingConsent !== true) return { ...base, status: 'rejected', reason: '用途许可为否或未知，不能采用为本次种子' };
    return { ...base, status: 'ready', reason: raw !== id ? '只修剪ID两端空格，保留原文' : '可采用的虚构种子' };
  });
  const preview: SeedPreview = { key: seedPreviewKey(state, pool), poolKey: poolKey(pool), rows, ids: rows.filter(row => row.status === 'ready').map(row => row.id), exclusionIds: [...new Set(exclusionIds)], duplicates: rows.filter(row => row.status === 'duplicate').length, rejected: rows.filter(row => row.status === 'rejected').length, rawText: state.seedText, origin: state.seedOrigin };
  return { state: { ...state, seedPreview: structuredClone(preview) }, error: null };
}
export function saveSeed(state: LookalikeState, pool: AudienceSource, sourceCurrent: boolean, ack: boolean, id: string, at: string) {
  const preview = state.seedPreview;
  if (!poolAllowed(state, sourceCurrent) || state.poolConfirmedKey !== poolKey(pool) || !preview || preview.key !== seedPreviewKey(state, pool) || !preview.ids.length) return { state, error: '先核对当前来源并解析至少一条有效种子；文本或来源变化后重新解析。' };
  if (!ack || !state.seedName.trim() || state.seedName.length > 60 || state.seeds.length >= 20 || state.seeds.some(seed => seed.id === id)) return { state, error: '填写1–60字符种子名称，并核对有效、重复及排除行；最多保留20个版本。' };
  const seed: SeedVersion = structuredClone({ id, version: state.seeds.length + 1, name: state.seedName.trim(), at, preview });
  return { state: { ...state, seeds: [...state.seeds, seed], selectedSeedId: id }, error: null };
}
export function importAudienceSeedDraft(state: LookalikeState, version: AudienceVersion, source: AudienceSource, sourceCurrent: boolean) {
  if (!sourceCurrent || !audienceSnapshotCurrent(version.snapshot.draft, version.snapshot, source) || !version.snapshot.eligible.length) return { state, error: '这个已保存人群没有当前有效来源及可用对象；先到受众页重新计算保存。' };
  if (version.snapshot.eligible.some(row => !virtualId(row.id))) return { state, error: '设计预览只接收虚构DEMO标识。' };
  return { state: { ...state, poolMode: 'audience' as const, poolConfirmedKey: '', seedText: 'consumer_id\n' + version.snapshot.eligible.map(row => row.id).join('\n'), seedName: `${version.snapshot.draft.name} v${version.version}`.slice(0,60), seedOrigin: `saved_audience:${version.id}:${version.version}:${version.snapshot.inputFingerprint}` }, error: null };
}
export function validateExpansionDraft(draft: ExpansionDraft) {
  const errors: Record<string, string> = {};
  for (const [key, value] of Object.entries(draft.weights)) if (!/^\d+$/.test(value) || +value > 10) errors[key] = '特征权重为0–10整数，0表示不采用。';
  if (!Object.values(draft.weights).some(value => +value > 0)) errors.weights = '至少采用一项特征。';
  if (!/^\d+$/.test(draft.threshold) || +draft.threshold > 100) errors.threshold = '规则相似度阈值为0–100整数。';
  if (!/^\d+$/.test(draft.limit) || +draft.limit < 1 || +draft.limit > 100) errors.limit = '输出上限为1–100整数。';
  return errors;
}
export function expansionContext(state: LookalikeState, pool: AudienceSource, sourceCurrent: boolean) {
  const seed = state.seeds.find(item => item.id === state.selectedSeedId);
  if (!poolAllowed(state, sourceCurrent) || state.poolConfirmedKey !== poolKey(pool) || !seed || seed.id !== state.seeds.at(-1)?.id || seed.preview.poolKey !== poolKey(pool) || seed.preview.key !== seedPreviewKey(state,pool) || Object.keys(validateExpansionDraft(state.draft)).length) return null;
  return JSON.stringify({ seed, pool, draft: state.draft, algorithm: expansionAlgorithm, excludeSeeds: true });
}
function knownTags(person: SampleProfile): Set<string> | null {
  if (person.tagResults && !Object.keys(person.tagResults).length) return null;
  if (person.tagResults) return Object.values(person.tagResults).some(value => value === null) ? null : new Set(Object.entries(person.tagResults).filter(([,value]) => value).map(([key]) => key));
  return person.tags === null ? null : new Set(person.tags);
}
function featureScore(a: SampleProfile, b: SampleProfile, feature: FeaturePart['feature']): { score: number | null; reason: string } {
  if (feature === 'country') return { score: !a.country || !b.country ? null : +(a.country === b.country), reason: `国家/地区相等：${a.country ?? '未知'} / ${b.country ?? '未知'}` };
  if (feature === 'tags') {
    if (!!a.tagResults !== !!b.tagResults) return {score:null,reason:'新旧标签计算范围不同，不能用未计算信息比较'};
    if (a.tagResults && b.tagResults && JSON.stringify(Object.keys(a.tagResults).sort()) !== JSON.stringify(Object.keys(b.tagResults).sort())) return { score:null,reason:'两者标签计算范围不一致，不能把未计算标签当作否' };
    const left=knownTags(a),right=knownTags(b);if (!left || !right) return { score:null,reason:'所选标签有未知项或标签集合缺失' };
    const union=new Set([...left,...right]);return {score:union.size ? [...left].filter(tag=>right.has(tag)).length/union.size : 1,reason:`标签交集${[...left].filter(tag=>right.has(tag)).length} / 并集${union.size}；两空集记1`};
  }
  const left=a[feature],right=b[feature],cap=feature==='orders'?10:180;
  if (left===null || right===null || !Number.isSafeInteger(left) || !Number.isSafeInteger(right) || left<0 || right<0) return {score:null,reason:feature==='orders'?'购买次数缺失或无效':'购买间隔缺失或无效'};
  return {score:1-Math.abs(Math.min(left,cap)-Math.min(right,cap))/cap,reason:`${left} / ${right}，封顶${cap}后比较差异`};
}
function computeExpansion(job: ExpansionJob, id: string, version: number, at: string): ExpansionRun {
  const groups=poolGroups(job.pool),seedIds=job.seed.preview.ids,seeds=seedIds.map(id=>groups.find(group=>group.id===id)!.variants[0]);
  const rows: ExpansionRow[]=groups.map(group=>{
    const person=group.variants[0];
    if (group.variants.length!==1 || !virtualId(person.id)) return { person:{id:person.id,country:null,tags:null,orders:null,recency:null,advertisingConsent:null},status:'invalid',score:null,parts:[],reasons:['身份无效或同ID来源冲突，全部版本隔离'],variants:structuredClone(group.variants) };
    if (job.seed.preview.exclusionIds.includes(person.id)) return {person,status:'seed',score:null,parts:[],reasons:['上传种子ID排除，不作为新客输出；不论该行是否成为有效种子'],variants:[]};
    const parts: FeaturePart[]=seeds.flatMap(seed=>(Object.entries(job.draft.weights) as [FeaturePart['feature'],string][]).filter(([,weight])=>+weight>0).map(([feature,weight])=>({seedId:seed.id,feature,weight:+weight,...featureScore(person,seed,feature)})));
    const score=parts.some(part=>part.score===null)?null:parts.reduce((sum,part)=>sum+part.score!*part.weight,0)/parts.reduce((sum,part)=>sum+part.weight,0);
    const status=score===null?'missing':score*100+1e-10<+job.draft.threshold?'below':person.advertisingConsent!==true?'consent':'eligible';
    return {person,status,score,parts,reasons:[status==='missing'?'所选特征不完整，不重新分配可见特征权重':status==='below'?'未达到本次规则阈值':status==='consent'?'规则命中，但广告用途许可为否或未知':'达到规则阈值且用途许可为是'],variants:[]};
  });
  const selected=rows.filter(row=>row.status==='eligible').sort((a,b)=>b.score!-a.score! || (a.person.id < b.person.id?-1:1));
  for (const row of selected.slice(+job.draft.limit)) {row.status='limited';row.reasons=['规则命中及许可满足，但超过本次输出数量上限；同分按ID排序'];}
  return structuredClone({id,version,at,contextKey:job.contextKey,seed:job.seed,pool:job.pool,draft:job.draft,algorithm:expansionAlgorithm,excludeSeeds:true,rows,exactDuplicates:groups.reduce((sum,group)=>sum+group.duplicates,0)});
}
export function runExpansion(state: LookalikeState, pool: AudienceSource, sourceCurrent: boolean, id: string, at: string, scenario: 'success'|'failed') {
  const errors=validateExpansionDraft(state.draft),contextKey=expansionContext(state,pool,sourceCurrent);
  if (Object.keys(errors).length || !contextKey || state.jobs.some(job=>job.id===id)) return {state,error:Object.values(errors).join(' ') || '先核对当前候选池和最新种子版本；ID重复或来源、种子文本变化后不能沿用旧解析。'};
  const seed=state.seeds.find(item=>item.id===state.selectedSeedId)!,failed=scenario==='failed';
  const job:ExpansionJob=structuredClone({id,contextKey,pool,seed,draft:state.draft,status:failed?'failed':'ready',runId:failed?null:id+':run',attempts:[{id:id+':attempt-1',at,status:failed?'failed':'ready',reason:failed?'虚构处理失败，未发布新结果':'完成本地规则比较'}]});
  const run=failed?null:computeExpansion(job,job.runId!,state.runs.length+1,at);
  return {state:{...state,jobs:[...state.jobs,job].slice(-20),...(run?{runs:[...state.runs,run].slice(-20),selectedRunId:run.id}:{})},error:null};
}
export function retryExpansion(state: LookalikeState, pool: AudienceSource, sourceCurrent: boolean, jobId: string, attemptId: string, at: string, scenario: 'success'|'failed') {
  const job=state.jobs.find(item=>item.id===jobId),context=expansionContext(state,pool,sourceCurrent);
  if (!job || job.status!=='failed' || job.id!==state.jobs.at(-1)?.id || job.contextKey!==context || job.attempts.some(attempt=>attempt.id===attemptId)) return {state,error:'只有最新失败任务能在原来源、种子及规则不变时重试；新资料另建运行，旧失败保留。'};
  const failed=scenario==='failed',next:ExpansionJob={...job,status:failed?'failed':'ready',runId:failed?null:job.id+':run',attempts:[...job.attempts,{id:attemptId,at,status:failed?'failed':'ready',reason:failed?'本地失败场景仍未完成':'同一冻结输入重试完成'}]};
  const run=failed?null:computeExpansion(next,next.runId!,state.runs.length+1,at);
  return {state:{...state,jobs:state.jobs.map(item=>item.id===jobId?next:item),...(run?{runs:[...state.runs,run].slice(-20),selectedRunId:run.id}:{})},error:null};
}
export const expansionRunCurrent=(state:LookalikeState,run:ExpansionRun,pool:AudienceSource,sourceCurrent:boolean)=>state.runs.at(-1)?.id===run.id && state.jobs.at(-1)?.runId===run.id && expansionContext(state,pool,sourceCurrent)===run.contextKey;
export function buildExpansionPackage(state:LookalikeState,run:ExpansionRun,pool:AudienceSource,sourceCurrent:boolean) {
  if (!expansionRunCurrent(state,run,pool,sourceCurrent) || JSON.stringify(state.runs.find(item=>item.id===run.id))!==JSON.stringify(run)) return null;
  return {schema_version:1,kind:'fictional_design_review_only',audience_id:run.id,version:run.version,name:run.seed.name+'扩展演示',sample_version:run.pool.version,count:run.rows.filter(row=>row.status==='eligible').length,sample_ids:run.rows.filter(row=>row.status==='eligible').map(row=>row.person.id),algorithm:run.algorithm,features:run.draft,seed_version:run.seed.version,seed_ids:run.seed.preview.ids,excluded_seed_ids:run.seed.preview.exclusionIds,pool_fingerprint:poolKey(run.pool),source:run.pool.provenance||{kind:'fixed_fictional_fixture'},created_at:run.at,exclusions:Object.fromEntries(['seed','invalid','missing','below','consent','limited'].map(status=>[status,run.rows.filter(row=>row.status===status).length]))};
}
export function saveExpansionEvaluation(state:LookalikeState,run:ExpansionRun,id:string,at:string) {
  if (!state.runs.some(item=>item.id===run.id && JSON.stringify(item)===JSON.stringify(run)) || state.evaluations.some(item=>item.id===id)) return {state,error:'只对已保留的固定运行保存核对记录，不能篡改运行或重复保存。'};
  const scope=run.rows.filter(row=>!['seed','invalid'].includes(row.status) && row.person.advertisingConsent===true),draft=state.evaluationDrafts[run.id]||{},labels:Record<string,boolean>={};
  for (const row of scope) if (['positive','negative'].includes(draft[row.person.id])) labels[row.person.id]=draft[row.person.id]==='positive';
  if (!Object.keys(labels).length) return {state,error:'至少核对一个候选样本；未核对项不能自动判为负样本。'};
  let tp=0,fp=0,fn=0,tn=0;
  for (const row of scope) if(Object.hasOwn(labels,row.person.id)){const predicted=row.status==='eligible',expected=labels[row.person.id];if(predicted&&expected)tp++;else if(predicted)fp++;else if(expected)fn++;else tn++;}
  const complete=Object.keys(labels).length===scope.length,entry:ExpansionEvaluation={id,runId:run.id,version:state.evaluations.filter(item=>item.runId===run.id).length+1,at,labels,covered:Object.keys(labels).length,total:scope.length,truePositive:tp,falsePositive:fp,falseNegative:fn,trueNegative:tn,precision:complete&&tp+fp?tp/(tp+fp):null,recall:complete&&tp+fn?tp/(tp+fn):null,complete};
  return {state:{...state,evaluations:[...state.evaluations,structuredClone(entry)].slice(-30)},error:null};
}
