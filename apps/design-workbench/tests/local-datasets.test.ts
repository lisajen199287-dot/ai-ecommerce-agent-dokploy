import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {csvMapping,editCsvDraft,initialFields,rawKindLabels,restoreCsvDraft,setCsvKind} from '../src/local-datasets.ts';
import {localDatasetSamples} from '../src/local-dataset-samples.ts';

test('local raw types cover the existing raw contract exactly without derived dataset kinds',()=>{
  const schema=JSON.parse(readFileSync(new URL('../../../contracts/resources.schema.json',import.meta.url),'utf8'));
  assert.deepEqual(Object.keys(rawKindLabels).sort(),schema.$defs.RawDatasetKind.enum.toSorted());
  assert.equal('standardized' in rawKindLabels,false);
});
test('foreign identifiers remain immutable strings without becoming the order unique key',()=>{
  const fields=initialFields('order',['account_id','order_id','consumer_id','product_id','sku','created_at']);
  assert.deepEqual(fields.identity,['account_id','order_id']);
  assert.deepEqual(fields.identifierFields,['account_id','order_id','consumer_id','product_id','sku']);
  const draft={...restoreCsvDraft(null),kind:'order' as const,text:'account_id,order_id,consumer_id,product_id,sku,created_at\nA,000001,900719925474099312345,P001,S001,\n',...fields};
  const mapping=csvMapping(draft);assert.deepEqual(mapping.identity_fields,['field_0','field_1']);assert.equal(mapping.fields[2].target.type,'identifier');assert.match(draft.text,/900719925474099312345/);
});
test('editing values preserves custom field roles while new headers require a fresh selection',()=>{
  const draft=restoreCsvDraft(JSON.stringify({kind:'consumer',text:'consumer_id,note\n01,first\n',identifierFields:['consumer_id','note'],identity:['note']}));
  const edited=editCsvDraft(draft,'consumer_id,note\n01,second\n');assert.deepEqual(edited.identity,['note']);assert.deepEqual(edited.identifierFields,['consumer_id','note']);
  const changed=editCsvDraft(draft,'consumer_id,comment\n01,second\n');assert.deepEqual(changed.identity,['consumer_id']);assert.equal(changed.identifierFields.includes('note'),false);
});
test('changing type retains CSV and foreign identifiers but uses the new entity key',()=>{
  const before=restoreCsvDraft(JSON.stringify({kind:'order',text:'order_id,consumer_id\n01,C01\n'}));const next=setCsvKind(before,'consumer');
  assert.equal(next.text,before.text);assert.deepEqual(next.identity,['consumer_id']);assert.ok(next.identifierFields.includes('order_id'));
});
test('draft restoration cannot restore confirmation or unknown type and mapping rejects non-identifier keys',()=>{
  const draft=restoreCsvDraft(JSON.stringify({kind:'standardized',text:'id,title\n01,A\n',confirmed:true,identity:['id','missing'],identifierFields:[]}));assert.equal(draft.kind,'product');assert.equal('confirmed' in draft,false);assert.deepEqual(draft.identity,['id']);assert.deepEqual(draft.identifierFields,['id']);
  assert.throws(()=>csvMapping({...draft,identifierFields:[]}));assert.deepEqual(restoreCsvDraft('{invalid'),restoreCsvDraft(null));
});
test('packaged samples retain the exact source bytes and show synthetic source labels',()=>{
  for(const sample of localDatasetSamples){
    const bytes=readFileSync(new URL('../../../'+sample.source,import.meta.url));assert.equal(createHash('sha256').update(bytes).digest('hex'),sample.sha256);assert.equal(sample.csv,bytes.toString('utf8'));assert.match(sample.title,/虚构|合成/);
  }
});
