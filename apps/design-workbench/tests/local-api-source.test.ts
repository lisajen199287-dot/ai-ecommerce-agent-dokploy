import test from 'node:test';
import assert from 'node:assert/strict';
import { apiDraft, apiDraftKey, apiDraftStale, apiDraftDirty, changeApiField, restoreApiDraft, validateApiDraft, connectionReadScope, connectionSourceLabel, connectionResourceKey, type ApiSource } from '../src/local-api-source.ts';

const ref = { id: 'map', revision: 1, sha256: 'sha' };
const source: ApiSource = { id:'source',enabled:true,connection:null,active_job:null,latest_job:null,latest_dataset:null,dataset_kind:'product',
  profile:{name:'Fictional API',mapping_version:ref,expected_version:null,account:{account_id:'fixture'}},
  fields:[{source_field:'id',target:{id:'id',label:'ID',type:'identifier',required:true}},{source_field:'title',target:{id:'title',label:'Name',type:'text',required:false}}],identity_fields:['id'] };
const id = '00000000-0000-4000-8000-000000000001';
test('fixed CSV reads request file capability and display file format without a fabricated URL', () => {
  const file = {...source,profile:{...source.profile!,connector:'csv',source:{kind:'csv',file:{byte_length:123}}}};
  assert.equal(connectionReadScope(file),'read_uploaded_records');assert.match(connectionSourceLabel(file),/CSV.*123.*UTF-8/);
  const api = {...source,profile:{...source.profile!,connector:'api',source:{kind:'api',base_url:'https://example.test',resource_path:'/records'}}};
  assert.equal(connectionReadScope(api),'read_records');assert.equal(connectionSourceLabel(api),'https://example.test/records');
});
test('source draft isolation and exact connection-definition CAS', () => {
  const draft=apiDraft(source,id);assert.notEqual(apiDraftKey('a','s'),apiDraftKey('b','s'));assert.notEqual(apiDraftKey('a','s'),apiDraftKey('a','t'));
  assert.equal(apiDraftStale(draft,source),false);assert.equal(apiDraftDirty(draft,source),false);
  assert.equal(apiDraftStale(draft,{...source,profile:{...source.profile!,expected_version:ref}}),true);
  assert.equal(apiDraftStale({...draft,expected_version:ref},{...source,profile:{...source.profile!,expected_version:{...ref,sha256:'changed'}}}),true);
});
test('renaming an identity field carries key selection; text conversion removes it', () => {
  const initial=apiDraft(source,id);const changed=changeApiField(initial,0,{id:'product_id'});
  assert.deepEqual(changed.identity_fields,['product_id']);assert.deepEqual(initial.identity_fields,['id']);assert.equal(validateApiDraft(changed).length,0);
  const text=changeApiField(changed,0,{type:'text'});assert.deepEqual(text.identity_fields,[]);assert.match(validateApiDraft(text)[0].message,/唯一键/);
});
test('duplicate field names, empty labels and unknown identity keys have actionable fields', () => {
  const draft=changeApiField(apiDraft(source,id),1,{id:'id',label:''});draft.name='';draft.identity_fields=['missing'];
  assert.deepEqual(validateApiDraft(draft).map(v=>v.field),['name','field-1','label-1','identity']);
});
test('fixing a duplicate text field cannot steal another field identity selection', () => {
  const duplicate=changeApiField(apiDraft(source,id),1,{id:'id'});
  const fixed=changeApiField(duplicate,1,{id:'title'});
  assert.deepEqual(fixed.identity_fields,['id']);assert.equal(validateApiDraft(fixed).length,0);
});
test('reload retains dirty and stale drafts but rejects malformed cross-source shapes', () => {
  const draft=apiDraft(source,id);draft.name='Unsaved';draft.expected_version=ref;
  assert.deepEqual(restoreApiDraft(JSON.stringify(draft),source,id),draft);assert.equal(apiDraftDirty(draft,source),true);assert.equal(apiDraftStale(draft,source),true);
  assert.deepEqual(restoreApiDraft('{bad',source,id),apiDraft(source,id));
  assert.deepEqual(restoreApiDraft(JSON.stringify({...draft,fields:[{source_field:'foreign'}]}),source,id),apiDraft(source,id));
  assert.deepEqual(restoreApiDraft(JSON.stringify({...draft,expected_version:{id:'x'}}),source,id),apiDraft(source,id));
});

test('MySQL requests the registered table and displays the fixed database without credentials', () => {
  const sql = {...source,resource_key:'商品`表',profile:{...source.profile!,connector:'mysql',source:{kind:'mysql',host:'127.0.0.1',port:33071,database:'fictional',tables:['商品`表']}}};
  assert.equal(connectionReadScope(sql),'read_records');assert.equal(connectionResourceKey(sql),'商品`表');
  assert.equal(connectionSourceLabel(sql),'MySQL · 127.0.0.1:33071/fictional · 商品`表');assert.equal(connectionResourceKey(source),'records');
});
