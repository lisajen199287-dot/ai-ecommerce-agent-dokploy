import test from 'node:test';
import assert from 'node:assert/strict';
import {sourceReviewForm,restoreSourceReviewForm,sourceReviewProblem,fullPointEvidence,type SourceReviewContext} from '../src/local-copy-source-review.ts';
const ref={id:'copy',revision:1,sha256:'hash'};
const ctx={copy:{version:ref},selling_points_version:{...ref,id:'source'},review_version:null,current_review:null,source:{selling_points:[{claim:'😀 304 steel.'}]},units:[{id:'headline:0:6',field:'headline',quote:'A copy',position:{start:0,end:6,offset_unit:'utf16_code_unit'}}]} as SourceReviewContext;
test('new copy starts unknown and source statements require exact version/reasons/evidence',()=>{
 const f=sourceReviewForm(ctx);assert.equal(f.entries[0].disposition,'unknown');assert.equal(f.limitations_checked,false);assert.equal(sourceReviewProblem(ctx,f),null);
 f.entries[0].disposition='supported';assert.ok(sourceReviewProblem(ctx,f));f.entries[0].note='Compared source';assert.ok(sourceReviewProblem(ctx,f));f.entries[0].evidence=[fullPointEvidence(ctx,0)];assert.equal(sourceReviewProblem(ctx,f),null);
 assert.equal(f.entries[0].evidence[0].position.end,13);
 assert.deepEqual(restoreSourceReviewForm(JSON.stringify(f),ctx),f);
 assert.equal(restoreSourceReviewForm(JSON.stringify({...f,copy_version:{...ref,id:'new-copy'}}),ctx).entries[0].disposition,'unknown');
 assert.equal(restoreSourceReviewForm('{',ctx).entries[0].disposition,'unknown');
});
test('missing or duplicated units are never restored as a finished operator review',()=>{
 const f=sourceReviewForm(ctx);assert.deepEqual(restoreSourceReviewForm(JSON.stringify({...f,entries:[]}),ctx),sourceReviewForm(ctx));
 const other={...ctx,units:[...ctx.units,{...ctx.units[0],id:'body:0:6'}]};const duplicate={...sourceReviewForm(other),entries:[f.entries[0],f.entries[0]]};assert.equal(restoreSourceReviewForm(JSON.stringify(duplicate),other).entries[1].unit_id,'body:0:6');
});
