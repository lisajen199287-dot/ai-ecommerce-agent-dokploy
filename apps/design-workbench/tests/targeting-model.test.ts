import test from 'node:test';
import assert from 'node:assert/strict';
import {decision,emptySelection,fromRules,screen,selectionError,selectionSummary,tagCondition,targetRoute,toRules,type TargetSource} from '../src/targeting-model.ts';
import type {Snapshot,Version} from '../src/local-api.ts';
import type {PackageSetup} from '../src/local-packages.ts';

const tags=['黄金会员','白银会员','累计消费满 200 元'].map((label,i)=>({id:'tag:'+i,label,type:'boolean'}));
const fields=[{id:'id',label:'用户ID',type:'identifier'},{id:'city',label:'城市',type:'text'},...tags];
const source:TargetSource={snapshot:{} as Snapshot,keys:['id'],when:'',current:true,tags,fields,people:[
  ['U001','杭州','true','false','true'],['U002','上海','false','false','false'],
  ['U003',null,'false','true','true'],['U004','苏州','false','false','false'],['U005','北京','false','true','false']
].map(row=>({id:row[0]!,matches:[],pending:[],values:Object.fromEntries(fields.map((f,i)=>[f.id,row[i]]))}))};
const gold=tagCondition('tag:0'),silver=tagCondition('tag:1'),spent=tagCondition('tag:2');
test('empty selection is not an implicit all-members package',()=>{
  const draft=emptySelection();
  assert.ok(selectionError(draft,source));
  assert.deepEqual(screen(source,toRules(draft)).matched,[]);
});
test('intersection, union and global exclusions keep the group parentheses and count people once',()=>{
  const draft=emptySelection();
  const match=()=>screen(source,toRules(draft)).matched.map(p=>p.id);
  draft.groups[0].conditions=[silver,spent];
  assert.deepEqual(match(),['U003']);
  draft.groups[0].combine='or';
  assert.deepEqual(match(),['U001','U003','U005']);
  draft.excluded=['tag:0'];
  assert.deepEqual(match(),['U003','U005']);
  assert.equal(selectionSummary(toRules(draft),source),'（白银会员 或 累计消费满 200 元） 且 排除黄金会员');
  assert.deepEqual(fromRules(toRules(draft),tags),draft);
});
test('unknown tags stay unknown after exclusion and unrelated groups cannot silently include them',()=>{
  const draft=emptySelection(),copy=structuredClone(source);
  draft.groups[0].conditions=[spent];draft.excluded=['tag:0'];
  assert.deepEqual(screen(source,toRules(draft)).matched.map(p=>p.id),['U003']);
  copy.people[2].values['tag:0']=null;
  const result=screen(copy,toRules(draft));
  assert.equal(result.matched.length,0);assert.deepEqual(result.unknown.map(p=>p.id),['U003']);
  draft.groups[0].conditions.push(gold);
  assert.match(selectionError(draft,source),/同时包含/);
});
test('multiple groups combine tags with real profile properties',()=>{
  const draft=emptySelection();
  draft.groups[0]={combine:'or',conditions:[silver,gold]};
  draft.groups.push({combine:'and',conditions:[{field:'city',operator:'eq',value:'杭州',negated:false}]});
  assert.equal(selectionError(draft,source),'');
  assert.deepEqual(screen(source,toRules(draft)).matched.map(p=>p.id),['U001']);
  assert.equal(fromRules({...toRules(draft),combine:'or'},tags),null);
});
test('only the built-in fictional scope offers demo export and decisions exclude denied or unknown users',()=>{
  const basis={id:'1',sha256:'abc',revision:1} as Version;
  const setup={fixture_only:true,scope:'local_synthetic_fixture_only',basis_version:basis,permission:null} as PackageSetup;
  const selected=source.people.slice(0,2),check=()=>decision(setup,selected,source.keys,0);
  assert.equal(decision(null,selected,source.keys).state,'blocked');
  assert.equal(check().state,'demo');
  setup.scope='approved_source_local_export_only';
  assert.equal(check().state,'review');
  setup.permission={basis_version:basis,version:basis,profile_version:basis,expires_at:'2026-12-01T12:00:00Z',decisions:[{identity:['U001'],state:'allow'},{identity:['U002'],state:'unknown'}]};
  assert.equal(check().state,'review');
  setup.permission.decisions[1].state='withdrawn';
  assert.equal(check().count,1);
  setup.permission.expires_at='1969-12-01T12:00:00Z';
  assert.equal(check().state,'review');
  assert.equal(targetRoute('s','p','detail','v'),'#/ads/audiences?run=local&workspace=s&profile=p&view=detail&version=v');
});
