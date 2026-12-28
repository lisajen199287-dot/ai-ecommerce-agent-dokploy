import test from 'node:test';
import assert from 'node:assert/strict';
import {restoreComplexDraft,complexPolicyMatches,complexDetectionInput,type ComplexPolicy} from '../src/local-complex-issues.ts';
const ref=(id:string)=>({id,revision:1,sha256:'a'.repeat(64)});
const p:ComplexPolicy={version:ref('p'),policy_id:'policy',definition:{active:true,name:'fixed',conversation_version:ref('c'),meaning_version:ref('m'),emotion_version:ref('e'),history_snapshot:null}};
test('restore only bounded original selection identifiers and never a confirmation',()=>{const id='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';const v=restoreComplexDraft(JSON.stringify({context:id,meaning:'invalid',name:'核对',confirmed:true}));assert.equal(v.context,id);assert.equal(v.meaning,'');assert.ok(!('confirmed' in v));assert.equal(restoreComplexDraft('{bad').context,'');});
test('full versions and explicit unknown history must match fixed policy',()=>{assert.ok(complexPolicyMatches(p,ref('c'),ref('m'),ref('e'),null));assert.ok(!complexPolicyMatches(p,{...ref('c'),sha256:'b'.repeat(64)},ref('m'),ref('e'),null));assert.ok(!complexPolicyMatches(p,ref('c'),ref('m'),ref('e'),ref('history')));});
test('original four input references use explicit local evaluation and paused policy refuses',()=>{assert.deepEqual(complexDetectionInput(p),{conversation_version:ref('c'),meaning_version:ref('m'),emotion_version:ref('e'),policy_version:ref('p'),calculation_mode:'evaluation',purpose:'analytics'});assert.throws(()=>complexDetectionInput({...p,definition:{...p.definition,active:false}}));});
