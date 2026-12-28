import {test} from 'node:test';
import assert from 'node:assert/strict';
import {copyChoices,copyEditLimits,copyActionLimits,copyTextChanged,copyJobName,activeCopyJob} from '../src/local-copy.ts';

test('Requested styles preserve labels and reject ambiguous duplicates or oversized matrices',()=>{
 assert.deepEqual(copyChoices('促销吼叫\n场景种草,理性说明').items,['促销吼叫','场景种草','理性说明']);assert.equal(copyChoices('en,en').valid,false);assert.equal(copyChoices('').valid,false);assert.equal(copyChoices(Array.from({length:11},(_,i)=>'s'+i).join(',')).valid,false);assert.equal(copyChoices('bad\0style').valid,false);
});
test('Copy edit limits count full Unicode characters without truncating the draft',()=>{
 const headline='😀'.repeat(1000),body='字'.repeat(4000);assert.deepEqual(copyEditLimits(headline,body),{headline:1000,body:4000,valid:true});assert.equal(copyEditLimits(headline+'😀',body).valid,false);assert.equal(copyEditLimits('Title',body+'字').valid,false);assert.equal(headline.length,2000);assert.equal(copyEditLimits(' ','text').valid,false);assert.equal(copyEditLimits('Title','x\0y').valid,false);
});
test('Unknown task states cannot be represented as saved alternatives',()=>{
 assert.equal(copyJobName('succeeded'),'备选版本已保存');assert.equal(copyJobName('partially_succeeded'),'状态待核对');assert.equal(copyJobName('unexpected'),'状态待核对');assert.equal(activeCopyJob(null),false);
});
test('Action text edits invalidate the fixed copy while legacy absent and empty fields agree',()=>{
 const saved={headline:'Title',body:'Body'};assert.equal(copyTextChanged(saved,{...saved,cta:''}),false);assert.equal(copyTextChanged(saved,{...saved,cta:'View details'}),true);assert.deepEqual(copyActionLimits('😀'.repeat(300)),{characters:300,valid:true});assert.equal(copyActionLimits('😀'.repeat(301)).valid,false);assert.equal(copyActionLimits('bad\0text').valid,false);
});
