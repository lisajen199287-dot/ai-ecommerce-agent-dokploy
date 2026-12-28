import type {Version} from './local-api';
import {sameVersion,type PolicyRead} from './local-policies.ts';
export type ActionProposal={version:Version;workspace_id:string;kind:string;before_version:Version;payload_sha256:string;payload:{kind:string;previous_version:Version|null;candidate_version:Version};target:{platform:string;account_id:string;resource_type:string;external_id:string}};
export type ActionReview={id:string;proposal_version:Version;payload_sha256:string;reviewer_id:string;expires_at:string;decision:string};
export type ActionExecution={id:string;proposal_version:Version;review_id:string;state:string;receipts:{status:string;evidence:{id:string;origin:string;evidence_type:string;version:Version};external_object:{platform:string}|null}[]};
export type ActivationSetup={mode:string;actor_id:string;capabilities:Record<string,boolean>;explanation:string};
export type ActivationDetail={proposal:ActionProposal;reason:string;created_at:string;candidate:PolicyRead['definition'];sample:{version:Version;state:string;input_count:{value:number};accepted_count:{value:number};rejected_count:{value:number}};head:PolicyRead['head'];review:ActionReview|null;execution:ActionExecution|null;state:string;issue:string;mode:string};
export type ActivationSummary={version:Version;reason:string;candidate_version:Version;created_at:string;state:string};
export const activationNames:Record<string,string>={awaiting_review:'等待复核',approved:'复核通过，尚未执行',rejected:'复核已拒绝',review_expired:'复核已过期',stale:'依据已改变',confirmed:'本机执行已确认'};
export function activationControls(setup:ActivationSetup|null,value:ActivationDetail|null,at:number){
  const allowed=(capability:string)=>setup?.mode==='local_test_only'&&setup.capabilities[capability]===true;
  const expired=!!value?.review&&(!Number.isFinite(Date.parse(value.review.expires_at))||Date.parse(value.review.expires_at)<=at);
  const open=value?.mode==='local_test_only'&&['awaiting_review','approved','rejected','review_expired'].includes(value.state);
  return {prepare:allowed('policy.prepare'),approve:!!open&&allowed('policy.review')&&(value?.state!=='approved'||expired),reject:!!open&&allowed('policy.review')&&value?.state!=='rejected',execute:!!open&&allowed('policy.execute')&&value?.state==='approved'&&value.review?.decision==='approved'&&!expired,expired};
}
export function confirmedInternalExecution(value:ActionExecution|null){return value?.state==='confirmed'&&value.receipts.length>0&&value.receipts.every(r=>r.status==='confirmed'&&r.external_object?.platform==='first_party'&&r.evidence.origin==='first_party'&&r.evidence.evidence_type==='channel_receipt');}
export function activationLabel(read:PolicyRead){
  const active=read.head.active_definition_version;
  if(!active)return '此规则尚未启用。';
  return sameVersion(active,read.definition.version)?'此定义已在本机测试配置启用。':`当前启用定义为版本${active.revision}；此处查看的是版本${read.definition.version.revision}。`;
}
