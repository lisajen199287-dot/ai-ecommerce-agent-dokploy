import {test} from 'node:test';
import assert from 'node:assert/strict';
import {freshCompose,restoreCompose,composeProblem,composeJobName,compositionReviews,compositionReviewPath} from '../src/local-compose.ts';
import {verifiedArtifactBytes} from '../src/local-images.ts';
test('Composer selection restores only the same workspace and valid saved identifiers',()=>{
 const draft={...freshCompose('space'),copyId:'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'};assert.deepEqual(restoreCompose(JSON.stringify(draft),'space'),draft);assert.deepEqual(restoreCompose(JSON.stringify(draft),'other'),freshCompose('other'));assert.equal(restoreCompose(JSON.stringify({...draft,imageId:'https://example.invalid/private'}),'space').copyId,'');
});
test('Rendering readiness distinguishes environment, transparent source and pending fixed inputs',()=>{
 assert.match(composeProblem(null,null,null,null,null),/排版环境/);const setup={enabled:true,renderer_version:{id:'r',revision:1,sha256:'a'},warning:''};assert.match(composeProblem(setup,null,null,null,null),/透明图片/);assert.match(composeProblem(setup,{has_transparency:false} as never,null,null,null),/不透明/);assert.match(composeProblem(setup,{has_transparency:true} as never,null,null,null),/模板/);
});
test('Unknown composition task states do not imply a successful image',()=>{assert.equal(composeJobName('succeeded'),'固定素材已保存');assert.equal(composeJobName('unknown'),'状态待核对');});
test('Composition loads the attached automatic check and retains explicit manual alternatives',()=>{
 const version={id:'copy',revision:2,sha256:'a'},automatic={id:'auto',revision:1,sha256:'b'},manual={version:{id:'manual',revision:1,sha256:'c'}};
 const copy={copy:{version},automatic_review:automatic},record={version:automatic,result:{data:{review:{content_version:version}}}};
 assert.deepEqual(compositionReviews(copy as never,[manual] as never,record as never),[record,manual]);
 assert.equal(compositionReviewPath(copy as never,'auto'),'automatic-reviews');assert.equal(compositionReviewPath(copy as never,'manual'),'reviews');
 assert.deepEqual(compositionReviews({copy:{version}} as never,[manual] as never,null),[manual]);
 assert.throws(()=>compositionReviews({...copy,copy:{version:{...version,revision:3}}} as never,[] as never,record as never),/版本不符/);
});
test('Subject preview uses the guarded composition endpoint and retains distinct HTTP failures',async()=>{
 const original=globalThis.fetch;let requested='';globalThis.fetch=async(input)=>{requested=String(input);return new Response(JSON.stringify({detail:'固定输入已修订'}),{status:409,headers:{'Content-Type':'application/problem+json'}});};
 try{await assert.rejects(verifiedArtifactBytes('space','local-test-token',{version:{id:'image',revision:1,sha256:'0'.repeat(64)},media_type:'image/png',byte_length:10,expires_at:null,download_state:'ready',source_versions:[]},'creative_subject'),(error:unknown)=>error instanceof Error&&error.message==='固定输入已修订'&&(error as {status?:number}).status===409);
   const path='__aiec/local/workspaces/space/creative/images/image/content';
   for(const base of ['https://test.invalid/','https://test.invalid/store/']){
     assert.equal(new URL(requested,base+'#/ads/creative').href,base+path);
   }
 }finally{globalThis.fetch=original;}
});
