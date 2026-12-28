import assert from 'node:assert/strict';
import test from 'node:test';
import { prepareFiles, memberExample, recommendedRules, csvSource, summarize, cleanedCsv, locateRecord, issueAdvice } from '../src/integration-model.ts';
import { standardizationDefinition, type DataRecord, type Quality } from '../src/local-api.ts';
import { parseCsv } from '../src/data-preparation.ts';

test('example auto-selects the user key and proposes only safe defaults', () => {
  const data = prepareFiles([{name:'示例会员.csv', text:memberExample}]);
  assert.equal(data.rows.length, 6);
  assert.deepEqual(data.identity,['用户ID']);
  const {fields, identity} = csvSource(data,data.identity);
  const rules = standardizationDefinition(fields,recommendedRules(fields),identity);
  assert.deepEqual(rules.duplicate_keys,['field_0']);
  assert.equal(rules.duplicate_mode,'merge_exact');
  assert.deepEqual(rules.transformations.map(r=>r.operation), ['trim','trim','parse_decimal','uppercase']);
  assert.deepEqual(rules.imputations,[{method:'constant',field_id:'field_1',value:{type:'text',value:'未填写'}}]);
});

test('merge aligns by header and preserves leading zeroes, commas and lines', () => {
  const data = prepareFiles([
    {name:'a.csv',text:'\uFEFFuser_id,city\n0001,"New York, NY"'},
    {name:'b.csv',text:'city,user_id\n"Guang\nzhou",99990000000000000000001'},
  ]);
  assert.deepEqual(data.rows,[['0001','New York, NY'],['99990000000000000000001','Guang\nzhou']]);
  assert.deepEqual(parseCsv(data.text).document!.records.map(r=>r.cells), data.rows);
});

test('malformed inputs cannot be silently truncated or joined',()=>{
  for(const text of ['id,city\n','id,id\n1,2','id,city\n1,2,3','id,city\n'+('1,2\n'.repeat(501))]){
    assert.throws(()=>prepareFiles([{name:'test.csv',text}]));
  }
  assert.throws(()=>prepareFiles([{name:'a.csv',text:'id,city\n1,2'},{name:'b.csv',text:'id,level\n1,2'}]),/列名不一致/);
});

test('unrecognized columns require a decision and the chosen identifier is never imputed',()=>{
  const data=prepareFiles([{name:'a.csv',text:'编号,城市\n007,北京'}]);
  assert.deepEqual(data.identity,[]);
  assert.throws(()=>csvSource(data,[]));
  const {fields}=csvSource(data,['城市']);
  assert.deepEqual(recommendedRules(fields).field_1,{operation:'',fill:''});
});

test('report counts changes to retained rows only and preserves the rejected rows for review',()=>{
  const cells=(value:string|null):DataRecord['cells']=>[{field_id:'city',cell:{value,state:value===null?'unknown':'known',type:'text'}}];
  const rows=['retained','merged','rejected','retained'].map((disposition,i)=>({
    record_id:String(i),disposition,reasons:[],before:cells(i===3?' 杭州 ':null),after:cells(i===3?'杭州':'未填写')}));
  const quality:Quality={rows,input_count:4,output_count:2,merged_count:1,rejected_count:1};
  const result=summarize(quality,[{id:'city',type:'text',label:'城市'}]);
  assert.deepEqual([result.accepted.length,result.entries.length,result.filled,result.formatted],[2,4,1,1]);
  assert.match(result.entries[3].changes[0].text,/␣杭州␣/);
});

test('export escapes formula-like input and retains text identifiers for spreadsheet readers',()=>{
  const csv = cleanedCsv([{id:'id',type:'identifier',label:'ID'}], ['0001','=1+2','a,"b"'].map(value=>[{field_id:'id',cell:{type:'identifier',value,state:'known'}}]));
  assert.deepEqual(parseCsv(csv).document!.records.map(r=>r.cells[0]),["0001","'=1+2",'a,"b"']);
});

test('identify each conflict in the original file even when the batch has multiple sources',()=>{
  const files=[{name:'商城.csv',count:3},{name:'平台.csv',count:4}];
  assert.equal(locateRecord(2,files),'商城.csv · 第 3 条');
  assert.equal(locateRecord(3,files),'平台.csv · 第 1 条');
  assert.equal(locateRecord(5,[]),'第 6 条');
  assert.match(issueAdvice(['同一去重键存在冲突值']),/同一用户/);
  assert.match(issueAdvice(['去重身份不完整。']),/补全用户 ID/);
});
