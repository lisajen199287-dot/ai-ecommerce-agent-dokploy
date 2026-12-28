import test from 'node:test';
import assert from 'node:assert/strict';
import {freshConcept,restoreConcept,conceptWindowProblem,conceptDefinition,conceptDirty,conceptRuleCurrent,formFromConceptRule,conceptSourceFields,conceptExcerpt,type ConceptRule,type ConceptSource} from '../src/local-concepts.ts';
import {initialFields,restoreCsvDraft} from '../src/local-datasets.ts';

const ref={id:'11111111-1111-4111-8111-111111111111',revision:1,sha256:'a'.repeat(64)};
const form=()=>({...freshConcept('one').form,baselineStart:'2026-10-09T00:00:00.000000001Z',baselineEnd:'2026-10-16T00:00:00.000000002Z',currentStart:'2026-10-16T00:00:00.000000003Z',currentEnd:'2026-10-23T00:00:00.000000004Z',market:'US'});

test('window comparison preserves nanoseconds and offset equivalence; no rounded equal lengths',()=>{
 const f=form();assert.equal(conceptWindowProblem(f),'');assert.match(conceptWindowProblem({...f,currentEnd:'2026-10-23T00:00:00.000000003Z'}),/等长/);
 assert.equal(conceptWindowProblem({...f,currentEnd:'2026-10-23T08:00:00.000000004+08:00'}),'');assert.match(conceptWindowProblem({...f,baselineEnd:f.currentEnd}),/等长/);
 assert.match(conceptWindowProblem({...f,baselineStart:'2026-02-30T00:00:00Z'}),/RFC3339/);assert.match(conceptWindowProblem({...f,currentEnd:'2026-10-23T00:00:00-00:00'}),/RFC3339/);assert.match(conceptWindowProblem({...f,zone:'Unverified/Zone'}),/IANA/);
});
test('recovery keeps incomplete edits in their space and drops restored consent and foreign fields',()=>{
 const d=freshConcept('one');d.form.currentEnd='unfinished';d.sourceId=ref.id;const raw=JSON.stringify({...d,confirmed:true,token:'never recover'});const r=restoreConcept(raw,'one');assert.equal(r.form.currentEnd,'unfinished');assert.equal(r.sourceId,ref.id);assert.equal('confirmed' in r,false);assert.equal('token' in r,false);assert.equal(restoreConcept(raw,'two').sourceId,'');assert.equal(restoreConcept('{bad','one').sourceId,'');
});
test('fixed rule edits use semantic comparison; current window alone is a run input',()=>{
 const f=form(),r:ConceptRule={definition:{name:f.name,definition:conceptDefinition(f),version:ref},head:{policy_id:ref.id,latest_definition_version:ref}};
 assert.equal(conceptDirty({...f,currentEnd:'changed'},r),false);assert.equal(conceptDirty({...f,minimum:'3'},r),true);assert.equal(conceptDirty({...f,baselineStart:'changed'},r),true);assert.equal(conceptRuleCurrent(r),true);assert.equal(conceptRuleCurrent({...r,head:{...r.head,latest_definition_version:{...ref,revision:2}}}),false);
 const loaded=formFromConceptRule({...f,currentEnd:'keep current'},r);assert.equal(loaded.currentEnd,'keep current');assert.equal(loaded.baselineStart,f.baselineStart);
});
test('binding refers to actual mapped field IDs rather than display labels or column positions',()=>{
 const source={snapshot:{fields:['platform','post_id','published_at','market','text'].map((label,i)=>({label,id:'mapped_'+i}))}} as ConceptSource;assert.equal(conceptSourceFields(source).text,'mapped_4');assert.equal(conceptSourceFields(source).platform,'mapped_0');
 const headers=['platform','post_id','published_at','market','text'];assert.deepEqual(initialFields('ugc',headers).identity,['platform','post_id']);const d=restoreCsvDraft(JSON.stringify({kind:'ugc',text:headers.join(',')+'\ncommunity,SIM-1,2026-10-20T00:00:00Z,US,hello',name:'ugc.csv'}));assert.deepEqual(d.identity,['platform','post_id']);
});
test('original quote highlighting uses UTF16 and complete graphemes, checks bytes separately at caller',()=>{
 const corpus='prefix 👩🏽‍💻 cafe\u0301 REFILL LOOPS suffix',quote='REFILL LOOPS',start=corpus.indexOf(quote);const p={start,end:start+quote.length,offset_unit:'utf16_code_unit'},x=conceptExcerpt(corpus,p,quote,5);assert.equal(x.quote,quote);assert.ok(!/[\ud800-\udbff]$/.test(x.before));assert.throws(()=>conceptExcerpt(corpus,{...p,start:start+1},quote),/不匹配/);
 const accent=corpus.indexOf('e\u0301');assert.throws(()=>conceptExcerpt(corpus,{start:accent,end:accent+1,offset_unit:'utf16_code_unit'},'e'),/字素/);assert.throws(()=>conceptExcerpt(corpus,{...p,offset_unit:'codepoints'},quote),/不匹配/);
});
test('quote context remains on its source line without adjacent record headers or other posts',()=>{
 const corpus='[other record]\nother post text\n\n[current record]\nI hear refill loops today.\n\n[next record]\nnext post text',quote='refill loops',start=corpus.indexOf(quote),x=conceptExcerpt(corpus,{start,end:start+quote.length,offset_unit:'utf16_code_unit'},quote);assert.equal(x.before,'I hear ');assert.equal(x.after,' today.');assert.equal(x.omittedBefore,false);assert.equal(x.omittedAfter,false);
});
