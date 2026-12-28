import type {Version,Job} from './local-api.ts';
import type {Artifact} from './local-images.ts';
import type {AudienceDefinition} from './local-audiences.ts';
export type Decision='allow'|'deny'|'unknown'|'withdrawn';
export const decisionNames:Record<Decision,string>={allow:'允许本机导出',deny:'拒绝',unknown:'未知',withdrawn:'已撤回'};
export const packageIdentityKey=(identity:string[])=>JSON.stringify(identity);
const selectedDecision=(decisions:Record<string,Decision>,identity:string[])=>decisions[packageIdentityKey(identity)]||(identity.length===1?decisions[identity[0]]:undefined)||'unknown';
const sameVersion=(a:Version,b:Version)=>a?.id===b?.id&&a?.revision===b?.revision&&a?.sha256===b?.sha256;
export type SourceApproval={id:string;reviewed_by:string;reviewed_at:string;evidence_ref:string;expires_at:string;evidence_class:'non_personal_test_source'|'operator_asserted_source_authority'};
export type SourceDecision={identity:string[];state:Decision;evidence:string};
export type PackageSourceContext={profile_version:Version;consumer_namespace:string;identity_fields:string[];identities:string[][];lineage_sha256:string;lineage:{version:Version;kind:string;origin:string}[];source_record_registered:boolean;advertising_permission_granted:false};
export type Permission={version:Version;profile_version:Version;basis_version:Version;decisions:{identity:string[];state:Decision}[];expires_at:string};
export type PackageSetup={profile_version:Version;basis_version:Version;fixture_only:boolean;scope:string;identities:string[][];identity_fields?:string[];consumer_namespace?:string;source_decisions?:SourceDecision[];source_approval?:SourceApproval|null;permission:Permission|null;rules:AudienceDefinition[];formats:('csv'|'json')[];explanation:string};
export type PackageValue={version:Version;audience_version:Version;profile_snapshot:Version;permission_version:Version;basis_version:Version;eligible:number;excluded:number;condition_unknown:number;condition_unmatched:number;members:{identity:string[];state:Decision}[];excluded_members:{identity:string[];state:Decision}[];identity_fields?:string[];consumer_namespace?:string;format:'csv'|'json';fixture_only:boolean;usage_scope:string;artifact:Artifact};
export type PackageJob=Job&{input_versions:Version[];output_version:Version|null};
export type PackageDraft={profileId:string;ruleId:string;format:'csv'|'json';jobId:string};
export function packagePermissionCurrent(setup:PackageSetup,decisions:Record<string,Decision>,expires:string):boolean{
  return !!setup.permission&&sameVersion(setup.permission.profile_version,setup.profile_version)&&sameVersion(setup.permission.basis_version,setup.basis_version)&&Number.isFinite(Date.parse(expires))&&Date.parse(expires)>Date.now()&&Date.parse(expires)===Date.parse(setup.permission.expires_at)&&setup.permission.decisions.length===setup.identities.length&&new Set(setup.permission.decisions.map(d=>packageIdentityKey(d.identity))).size===setup.identities.length&&setup.identities.every(identity=>setup.permission?.decisions.some(d=>packageIdentityKey(d.identity)===packageIdentityKey(identity)&&d.state===selectedDecision(decisions,identity)));
}
export function restorePackageDraft(raw:string|null):PackageDraft{
  const empty:PackageDraft={profileId:'',ruleId:'',format:'csv',jobId:''};
  try{if(!raw||raw.length>2000)return empty;const value=JSON.parse(raw);if(!value||typeof value!=='object')return empty;const id=(v:unknown)=>typeof v==='string'&&/^[a-f0-9-]{36}$/.test(v)?v:'';return {profileId:id(value.profileId),ruleId:id(value.ruleId),format:value.format==='json'?'json':'csv',jobId:id(value.jobId)};}catch{return empty;}
}
export function packagePermissionInput(setup:PackageSetup,decisions:Record<string,Decision>,expires:string){
  const date=new Date(expires);if(!Number.isFinite(date.getTime())||!/(Z|[+-]\d{2}:\d{2})$/.test(expires))throw new Error('到期时间需包含时区，例如2026-11-01T12:00:00+08:00。');
  if(!(setup.fixture_only===true&&setup.scope==='local_synthetic_fixture_only')&&!(setup.scope==='approved_source_local_export_only'&&setup.source_approval&&setup.identity_fields?.length&&setup.consumer_namespace))throw new Error('来源尚无当前可核对的导出依据。');
  const entries=setup.identities.map(identity=>({identity,state:selectedDecision(decisions,identity)}));
  if(setup.source_decisions&&entries.some(e=>e.state==='allow'&&!setup.source_decisions?.some(v=>packageIdentityKey(v.identity)===packageIdentityKey(e.identity)&&v.state==='allow')))throw new Error('来源中的未知、拒绝或撤回不能改为允许。');
  if(setup.source_approval&&date.getTime()>Date.parse(setup.source_approval.expires_at))throw new Error('许可不能晚于来源记录的到期时间。');
  return {profile_version:setup.profile_version,basis_version:setup.basis_version,expected_version:setup.permission?.version||null,expires_at:date.toISOString(),decisions:entries};
}
export function packageInput(setup:PackageSetup,ruleId:string,format:'csv'|'json'){
  const rule=setup.rules.find(r=>r.version.id===ruleId);if(!rule||!sameVersion(rule.profile_version,setup.profile_version))throw new Error('选择与当前固定画像对应的已保存规则。');
  if(!setup.permission||!sameVersion(setup.permission.basis_version,setup.basis_version)||!sameVersion(setup.permission.profile_version,setup.profile_version)||!Number.isFinite(Date.parse(setup.permission.expires_at))||Date.parse(setup.permission.expires_at)<=Date.now())throw new Error('请先保存与当前来源一致、有效的逐项许可。');
  return {audience_version:rule.version,profile_snapshot:setup.profile_version,purpose:'advertising',destination:null,format};
}
