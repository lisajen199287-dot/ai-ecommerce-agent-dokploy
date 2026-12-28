import test from 'node:test';
import assert from 'node:assert/strict';
import {policyControls,definitionKey,storedPolicyVersion,sameVersion,type PolicyDefinition} from '../src/local-policies.ts';
import {standardizationDefinition,type Field} from '../src/local-api.ts';
const fields:Field[]=[{id:'id',label:'标识',type:'identifier'},{id:'amount',label:'数值',type:'text'},{id:'at',label:'时间',type:'text'}];
const ref={id:'00000000-0000-4000-8000-000000000001',revision:1,sha256:'a'.repeat(64)};
const rule=():PolicyDefinition=>({kind:'standardization',duplicate_keys:['id'],duplicate_mode:'merge_exact',transformations:[{field_id:'amount',operation:'parse_decimal'},{field_id:'at',operation:'parse_timestamp'}],imputations:[],unresolved_missing:'retain_unknown'});
test('固定规则载入完整保留参考、时序与常量，未配置字段保持原样',()=>{
 for(const item of [{method:'constant',field_id:'amount',value:{type:'decimal',value:'0'}},{method:'median',field_id:'amount',reference_snapshot:ref},{method:'forward_fill',field_id:'amount',partition_fields:['id'],order_field:'at',maximum_gap_seconds:60}]){
  const d={...rule(),imputations:[item]};const controls=policyControls(fields,['id'],d);assert.equal(controls.id.operation,'');assert.equal(definitionKey(standardizationDefinition(fields,controls,['id'])),definitionKey(d));
 }
});
test('不同身份键、未知字段和多步转换明确拒绝，不损坏原规则',()=>{
 const d=rule(),before=structuredClone(d);for(const candidate of [{...d,duplicate_keys:['amount']},{...d,transformations:[{field_id:'missing',operation:'trim'}]},{...d,transformations:[{field_id:'amount',operation:'trim'},{field_id:'amount',operation:'parse_decimal'}]}])assert.throws(()=>policyControls(fields,['id'],candidate),/不兼容|不能完整/);assert.deepEqual(d,before);
});
test('不以不同常量类型或填补方式丢失原定义换取载入成功',()=>{
 const d={...rule(),imputations:[{method:'constant',field_id:'amount',value:{type:'text',value:'0'}}]};assert.throws(()=>policyControls(fields,['id'],d),/无法完整/);
});
test('语义对象键顺序不产生假编辑，数组顺序及精确字符串仍区分',()=>{
 assert.equal(definitionKey({b:'1',a:{q:2,z:3}}),definitionKey({a:{z:3,q:2},b:'1'}));assert.notEqual(definitionKey(['1','2']),definitionKey(['2','1']));assert.notEqual(definitionKey('1'),definitionKey('1.0'));
});
test('恢复固定规则不接受假UUID、不完整摘要、超限或不安全修订',()=>{
 assert.deepEqual(storedPolicyVersion(JSON.stringify(ref)),ref);assert.equal(storedPolicyVersion(null),null);
 for(const v of [{...ref,id:'zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz'},{...ref,sha256:'abc'},{...ref,revision:0},{...ref,revision:2**54}])assert.throws(()=>storedPolicyVersion(JSON.stringify(v)),/无法恢复/);assert.throws(()=>storedPolicyVersion(' '.repeat(2001)),/无法恢复/);
});
test('同ID不同摘要或修订不是同一固定版本',()=>{assert.ok(sameVersion(ref,{...ref}));assert.equal(sameVersion(ref,{...ref,sha256:'b'.repeat(64)}),false);assert.equal(sameVersion(ref,{...ref,revision:2}),false);});
