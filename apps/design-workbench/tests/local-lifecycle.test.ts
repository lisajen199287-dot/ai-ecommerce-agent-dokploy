import test from 'node:test';
import assert from 'node:assert/strict';
import {restoreStateControl,statePayload,type StateSetup} from '../src/local-lifecycle.ts';
import type {SupportView} from '../src/local-support.ts';
const v={id:'context-1',revision:3,sha256:'a'.repeat(64)};
const setup={rule_version:{id:'rule',revision:1,sha256:'b'.repeat(64)},can_review:true,model_classification_verified:false,meaning:'local',definition:{allowed:{start:{from_states:['new'],to_state:'active'},update_topic:{from_states:['active','closing'],to_state:'active'},resolve:{from_states:['active'],to_state:'closing'},close:{from_states:['closing'],to_state:'closed'},reopen:{from_states:['closed'],to_state:'active'}}}} as StateSetup;
const view={conversation:{version:v,lifecycle:'active',topic:'原主题',intent_state:null,messages:[{id:'customer-old',sender:'consumer',visibility:'public',text:'旧问题'},{id:'customer-latest',sender:'consumer',visibility:'public',text:'🙂新问题'},{id:'private',sender:'consumer',visibility:'internal',text:'内部原话'}]}} as SupportView;
test('状态提交绑定完整当前版本及最新公开顾客原话，只表达人工复核来源',()=>{
 const p=statePayload(view,setup,'update_topic','复核主题',['complaint'],true,'  原因保留  ');
 assert.deepEqual(p.expected_version,v);assert.deepEqual(p.trigger_message_ids,['customer-latest']);assert.deepEqual(p.rule_version,setup.rule_version);assert.equal(p.reason,'  原因保留  ');assert.deepEqual(p.intent_update,{mode:'operator_review',labels:['complaint']});assert.equal('model_version'in p,false);assert.equal('actor_id'in p,false);
});
test('结束流程不会夹带主题或意图改写，无依据/空白/未知混合输入拒绝',()=>{
 const p=statePayload(view,setup,'resolve','不能夹带的主题',['purchase'],true,'人工核对结束阶段');assert.equal('topic'in p,false);assert.equal('intent_update'in p,false);
 assert.throws(()=>statePayload(view,setup,'update_topic','新主题',['constructor'],true,'原因'));
 assert.throws(()=>statePayload(view,setup,'close','主题',['unknown'],false,'原因'));
 assert.throws(()=>statePayload(view,setup,'update_topic','新主题',['unknown','query'],true,'原因'));
 assert.throws(()=>statePayload(view,setup,'update_topic','   ',['query'],true,'原因'));
});
test('保留早先表单但不恢复确认/权限，旧阶段操作改为当前允许操作',()=>{
 const raw=JSON.stringify({action:'start',topic:'旧主题',labels:['query'],reviewIntent:true,reason:'旧复核原因',basis:{...v,id:'older'},confirmed:true,can_review:true,actor_id:'injected'});const d=restoreStateControl(raw,view,setup);assert.equal(d.action,'update_topic');assert.equal(d.reason,'旧复核原因');assert.equal(d.basis.id,'older');assert.equal('confirmed'in d,false);assert.equal('actor_id'in d,false);assert.equal('can_review'in d,false);
 const invalid=restoreStateControl(JSON.stringify({topic:'x',reason:'x',labels:['unknown','query']}),view,setup);assert.equal(invalid.reason,'');
});
