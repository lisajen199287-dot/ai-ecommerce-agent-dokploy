import test from 'node:test';
import assert from 'node:assert/strict';
import {historyAnalysisInput,parseHistoryPending,historyEvidenceTurn,type HistoryAnalysis,type HistoryEvidence} from '../src/local-history-analysis.ts';
import {historyDraft,type HistorySetup} from '../src/local-support-history.ts';
const ref={id:'context',revision:1,sha256:'sha'},setup={connections:[{id:'fixture',account_id:'owned'}],retention_policy_ref:ref} as HistorySetup;
test('analysis uses all eligible archives independent of search page size, restoring original key/input',()=>{
 const draft={...historyDraft(),connection:'fixture',keyword:'0001'},input=historyAnalysisInput(draft,setup);
 assert.ok(!('page' in input));assert.equal(input.keywords,'0001');
 assert.deepEqual(parseHistoryPending(JSON.stringify({key:'same-original-key',payload:input})),{key:'same-original-key',payload:input});
 assert.equal(parseHistoryPending('{'),null);assert.equal(parseHistoryPending(JSON.stringify({key:'x',payload:{...input,connection_ids:[123]}})),null);
 assert.throws(()=>historyAnalysisInput({...draft,end:draft.start},setup));
});
test('corpus drilldown binds exact context, instance and public UTF16 quote',()=>{
 const evidence={context_version:ref,connection_id:'source',conversation_id:'conv'} as HistoryEvidence;
 const mention={message_id:'m',kind:'product',text:'tablet',position:{start:3,end:9,offset_unit:'utf16_code_unit'}};
 const report={analysis:{conversations:[{...evidence,semantic:{public_turns:[{message_id:'m',role:'consumer',text:'😀 tablet',source_version:ref}]}}]}} as HistoryAnalysis;
 assert.equal(historyEvidenceTurn(report,evidence,mention)?.text,'😀 tablet');
 assert.equal(historyEvidenceTurn(report,{...evidence,connection_id:'foreign'},mention),null);
 assert.equal(historyEvidenceTurn(report,{...evidence,context_version:{...ref,sha256:'different'}},mention),null);
 assert.equal(historyEvidenceTurn(report,evidence,{...mention,text:'x'}),null);
 assert.equal(historyEvidenceTurn(report,evidence,{...mention,text:'\ude00',position:{start:1,end:2,offset_unit:'utf16_code_unit'}}),null);
});
