import test from 'node:test';
import assert from 'node:assert/strict';
import {seedTextError,seedMappingDefinition,seedInputKey,seedInputProblems,restoreSeedDraft,seedJobName,seedRowReason,seedPending,type SeedBase,type SeedMapping,type SeedSetup} from '../src/local-seeds.ts';
import type {Artifact} from '../src/local-images.ts';
const version={id:'11111111-1111-4111-8111-111111111111',revision:1,sha256:'a'.repeat(64)};
const file:Artifact={version,media_type:'text/csv',byte_length:25,download_state:'ready',expires_at:null,source_versions:[]};
const kb:SeedBase={version,name:'Fictional',consumer_namespace:'fictional',identity_fields:['id','scope'],usage_policy_ref:version,created_at:'2026-10-31T00:00:00Z',evaluation_only:true};
const mapping:SeedMapping={version,name:'IDs',definition:{kind:'field_mapping',dataset_kind:'consumer',identity_fields:['id','scope'],fields:[]}};
const setup:SeedSetup={usage_policy_ref:version,processing_version:version,maximum_bytes:1048576,maximum_rows:500,evaluation_only:true};

test('UTF8 byte limits preserve the entire draft, handle astral characters and reject invalid Unicode',()=>{
 const exact='😀'.repeat(262144);assert.equal(seedTextError(exact),'');assert.match(seedTextError(exact+'😀'),/超过/);assert.equal(exact.length,524288);
 assert.match(seedTextError('a\0b'),/NUL/);assert.match(seedTextError('\ud800'),/Unicode/);assert.equal(seedTextError('consumer_id\n0001\n900719925474099312345\n'),'');
});
test('Composite mappings retain order and reject ambiguous duplicate sources or identity keys',()=>{
 const value=seedMappingDefinition([{source:' customer ',target:'id'},{source:'market',target:'scope'}]);
 assert.deepEqual(value.identity_fields,['id','scope']);assert.equal(value.fields[0].source_field,'customer');assert.equal(value.fields[0].target.type,'identifier');
 assert.throws(()=>seedMappingDefinition([{source:'x',target:'id'},{source:'x',target:'scope'}]));assert.throws(()=>seedMappingDefinition([{source:'x',target:'id'},{source:'y',target:'id'}]));
});
test('Changing any fixed file destination mapping authority or processor invalidates confirmation',()=>{
 const key=seedInputKey(file,kb,mapping,setup);assert.deepEqual(seedInputProblems(file,kb,mapping,setup,key),{});
 for(const [f,b,m,s] of [
  [{...file,version:{...version,sha256:'b'.repeat(64)}},kb,mapping,setup],
  [file,{...kb,version:{...version,revision:2}},mapping,setup],
  [file,kb,{...mapping,version:{...version,revision:2}},setup],
  [file,kb,mapping,{...setup,processing_version:{...version,revision:2}}],
  [file,kb,mapping,{...setup,usage_policy_ref:{...version,revision:2}}],
 ] as [Artifact,SeedBase,SeedMapping,SeedSetup][]){assert.ok(seedInputProblems(f,b,m,s,key).confirmation);}
 assert.ok(seedInputProblems(file,kb,{...mapping,definition:{...mapping.definition,identity_fields:['scope','id']}},setup,key).mapping);
});
test('Restored drafts retain exact identifiers and never restore a confirmation or trusted authority',()=>{
 const raw=JSON.stringify({text:'consumer_id\n0001\n900719925474099312345\n',method:'paste',artifact:file,filename:'test.csv',confirmed:true,usage_policy_ref:version});
 const value=restoreSeedDraft(raw);assert.equal(value.text,'consumer_id\n0001\n900719925474099312345\n');assert.deepEqual(value.artifact,file);assert.equal('confirmed' in value,false);assert.equal('usage_policy_ref' in value,false);
 assert.equal(restoreSeedDraft('{bad').artifact,null);assert.equal(restoreSeedDraft(JSON.stringify({artifact:{...file,byte_length:1048577}})).artifact,null);
});
test('Unknown processing states and reasons remain unknown rather than appearing saved',()=>{
 assert.equal(seedJobName('unexpected'),'状态待核对');assert.equal(seedRowReason('unexpected'),'处理原因待核对');assert.match(seedJobName('failed'),/失败/);
});
test('An unknown submission keeps its key after restored artifact fields change serialization order',()=>{
 const before={file:{media_type:'text/csv',version,byte_length:25},knowledge_base_version:version};
 const pending=seedPending(null,before,'original-key');
 const after={knowledge_base_version:{sha256:version.sha256,revision:1,id:version.id},file:{byte_length:25,version,media_type:'text/csv'}};
 assert.equal(seedPending(pending,after,'different-key').key,'original-key');
 assert.equal(seedPending(pending,{...after,knowledge_base_version:{...version,revision:2}},'different-key').key,'different-key');
});
