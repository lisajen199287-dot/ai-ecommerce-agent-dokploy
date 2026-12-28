import test from 'node:test';
import assert from 'node:assert/strict';
import {evaluationFeedbackPayload,evaluationMetricLabel,evaluationSourceLabel,evaluationErrorMessage,evaluationPath,newEvaluationDraft,restoreEvaluationDraft,restoreEvaluationPending} from '../src/local-reply-evaluation.ts';
const id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',version={id,revision:1,sha256:'a'.repeat(64)};
test('draft preserves original Unicode and unknown ratings across recovery',()=>{
 const draft={...newEvaluationDraft(1793548800000),reply:version,comment:'🙂 原话\n 0001',quality:'unrated' as const};
 assert.deepEqual(restoreEvaluationDraft(JSON.stringify(draft)),draft);
 assert.equal(evaluationFeedbackPayload(draft).comment,draft.comment);
 assert.equal(evaluationFeedbackPayload(draft).rating,'unrated');
 assert.throws(()=>evaluationFeedbackPayload({...draft,reply:null}));
 assert.equal(restoreEvaluationDraft(JSON.stringify({...draft,reply:{...version,revision:9007199254740992}})),null);
});
test('pending recovery retains exact key and payload and cannot inject a URL or actor',()=>{
 const draft={...newEvaluationDraft(),reply:version};
 const feedback=evaluationFeedbackPayload(draft);
 for(const [kind,payload] of [['observe',{context_version:version,message_id:id}],['feedback',feedback],['review',{feedback,relevance:'negative'}],['improve',{feedback_version:version,reason:'Missing source.',action:'Review the exact next reply.'}]] as const){
  const pending={kind,key:id,payload};assert.deepEqual(restoreEvaluationPending(JSON.stringify(pending)),pending);
 }
 assert.equal(restoreEvaluationPending(JSON.stringify({kind:'feedback',key:id,payload:{...feedback,actor:'consumer'}})),null);
 assert.equal(restoreEvaluationPending(JSON.stringify({kind:'https://evil.invalid',key:id,payload:{}})),null);
 assert.equal(restoreEvaluationPending('{'),null);
 assert.equal(restoreEvaluationPending(JSON.stringify({kind:'feedback',key:'bad',payload:feedback})),null);
 assert.equal(evaluationPath(id,'feedback'),'/v1/workspaces/'+id+'/reply-feedback');
 assert.throws(()=>evaluationPath('../outside','feedback'));
});
test('unrated metric stays unknown and zero positive out of known samples remains zero',()=>{
 assert.equal(evaluationMetricLabel({state:'unknown',positive:0,rated:0,unrated:2,ratio:null,percent:null}),'未知');
 assert.equal(evaluationMetricLabel({state:'observed',positive:0,rated:3,unrated:0,ratio:'0',percent:0}),'0 / 3 · 0%');
});

test('source names and unknown-response errors explain the user-facing meaning',()=>{assert.equal(evaluationSourceLabel('operator_review'),'运营人员复核');assert.equal(evaluationSourceLabel('signed_local_fixture_consumer'),'本机签名适配器（虚构反馈）');assert.equal(evaluationSourceLabel('unknown'),'来源待核对');assert.match(evaluationErrorMessage(new Error('Failed to fetch')),/提交结果需要核对/);assert.equal(evaluationErrorMessage(new Error('原来源已撤回')),'原来源已撤回');});
