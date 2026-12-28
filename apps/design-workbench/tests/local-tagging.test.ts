import test from 'node:test';
import assert from 'node:assert/strict';
import {tagDefinition,draftFromTagRule,restoreTagDraft,tagOperators,newTagDraft} from '../src/local-tagging.ts';
const fields=[{id:'consumer',label:'消费者',type:'identifier'},{id:'orders',label:'样本订单数',type:'decimal'},{id:'consent',label:'许可事实',type:'boolean'}];
test('tag builder preserves exact decimal thresholds, IDs and list whitespace without guessing permission',()=>{
 const t=newTagDraft('repeat','orders');t.label='样本复购';t.groups[0].conditions[0]={field:'orders',operator:'gte',valueText:'9007199254740993.000000000000000001',negated:true};
 const d=tagDefinition({name:'规则一',tags:[t]},fields);assert.equal(d.tags[0].conditions.groups[0].conditions[0].value,'9007199254740993.000000000000000001');assert.equal(d.unknown_behavior,'retain_unknown');
 t.groups[0].conditions[0]={field:'consumer',operator:'in',valueText:'0001\n\n 0002',negated:false};assert.deepEqual(tagDefinition({name:'列表',tags:[t]},fields).tags[0].conditions.groups[0].conditions[0].value,['0001',' 0002']);
});
test('tag rule roundtrip preserves groups, boolean false, negation and limits invalid field operations',()=>{
 const t=newTagDraft('permission','consent');t.label='许可拒绝';t.groups[0].conditions[0].valueText='false';t.groups[0].conditions[0].negated=true;
 const definition=tagDefinition({name:'规则',tags:[t]},fields);assert.equal(definition.tags[0].conditions.groups[0].conditions[0].value,false);
 const draft=draftFromTagRule({name:'规则',definition,version:{id:'1',revision:1,sha256:'a'.repeat(64)}});assert.deepEqual(tagDefinition(draft,fields),definition);assert.deepEqual(tagOperators('identifier'),['eq','contains','in']);
 draft.tags[0].groups[0].conditions[0].operator='gte';assert.throws(()=>tagDefinition(draft,fields),/适用比较/);
});
test('restored workspace draft strips confirmation and rejects malformed nested rules',()=>{
 const t=newTagDraft('a','consumer');t.label='人群';const raw=JSON.stringify({sourceId:'source',ruleId:'rule',resultId:'result',confirmed:true,draft:{name:'旧草稿',tags:[t]}});const saved=restoreTagDraft(raw);assert.equal(saved.sourceId,'source');assert.equal('confirmed' in saved,false);assert.equal(saved.draft.tags[0].label,'人群');
 assert.equal(restoreTagDraft('{bad').sourceId,'');assert.equal(restoreTagDraft(JSON.stringify({draft:{name:'bad',tags:[{groups:'bad'}]}})).draft.tags[0].key,'tag-1');
});

test('consumer sample bytes match saved fixture and preserve explicit source count and unknown language',async()=>{
 const fs=await import('node:fs');const crypto=await import('node:crypto');const {consumerTagCsv,consumerTagCsvSha256}=await import('../src/local-tagging-sample.ts');
 assert.equal(crypto.createHash('sha256').update(consumerTagCsv).digest('hex'),consumerTagCsvSha256);assert.equal(fs.readFileSync(new URL('../../../fixtures/consumer-tagging-20261030/consumer-facts.csv',import.meta.url),'utf8'),consumerTagCsv);
 const lines=consumerTagCsv.trimEnd().split('\n');const headers=lines.shift()!.split(',');const rows=lines.map(l=>Object.fromEntries(l.split(',').map((v,i)=>[headers[i],v])));
 assert.equal(rows.length,20);assert.equal(rows.reduce((n,r)=>n+Number(r.sample_record_count),0),60);assert.equal(rows.reduce((n,r)=>n+Number(r.explicit_paid_status_count),0),41);assert.equal(rows.reduce((n,r)=>n+Number(r.payment_status_unknown_count),0),1);assert.ok(rows.every(r=>r.language===''&&r.origin==='fictional'));
});

test('persisted rule key order cannot make an unchanged rule dirty after reload',async()=>{
 const {sameTagDefinition}=await import('../src/local-tagging.ts');const t=newTagDraft('a','orders');t.label='样本计数';t.groups[0].conditions[0]={field:'orders',operator:'gte',valueText:'2',negated:false};const original=tagDefinition({name:'规则',tags:[t]},fields);
 const saved=JSON.parse(JSON.stringify(original,(_key,value)=>value&&typeof value==='object'&&!Array.isArray(value)?Object.fromEntries(Object.entries(value).sort(([a],[b])=>a.localeCompare(b))):value));
 assert.deepEqual(saved,original);assert.equal(sameTagDefinition(original,saved),true);saved.tags[0].conditions.groups[0].conditions[0].negated=true;assert.equal(sameTagDefinition(original,saved),false);
});

test('valid Unicode policy keys and labels survive draft recovery without truncation',()=>{
 const t=newTagDraft('🧭'.repeat(100),'consumer');t.label='🌏'.repeat(200);t.groups[0].conditions[0].valueText='0001';const draft={name:'规则',tags:[t]};
 const restored=restoreTagDraft(JSON.stringify({draft,ruleId:'saved'}));assert.equal(restored.draft.tags[0].key,t.key);assert.equal(restored.draft.tags[0].label,t.label);assert.equal(tagDefinition(restored.draft,fields).tags[0].key,t.key);
});
