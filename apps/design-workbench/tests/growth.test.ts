import {test} from 'node:test';
import assert from 'node:assert/strict';
import {checkFile,compareChoices,compatible,csvText,matchSeeds,planSteps,readCsv,sameUsers,selectedRows,tkMinimum,type Plan} from '../src/growth-model.ts';
import type {LookField,LookReport,LookSource} from '../src/local-lookalike.ts';

const field=(id:string,label:string,type='text'):LookField=>({id,label,type,sensitivity:'ordinary',required:false});
const version={id:'p1',revision:1,sha256:'abc'};
const source:LookSource={name:'会员',fields:[field('uid','用户ID'),field('spend','累计消费','decimal'),field('level','会员等级'),
  field('phone','手机'),field('currency','币种'),{...field('value','敏感字段'),sensitivity:'sensitive'},field('tag:1','黄金会员','boolean')],
  version,mapping_version:version,consumer_namespace:'shop',identity_fields:['uid'],state:'ready',window:null,behavior_data_as_of:null};
const member=(uid:string,level:string,spend:string,currency='CNY')=>({id:uid,values:{uid,level,spend,currency,phone:uid,value:uid},matches:[],pending:[]});
const people=[member('001','黄金','358.00'),member('002','白银','255.00')];

test('seed CSV preserves zeros, separates invalid, duplicate and missing IDs',()=>{
  const input=readCsv('\ufeff用户ID,备注\r\n 001 ,a\r\n001,b\r\n1,c\r\n,blank\r\n002,d\r\n');
  assert.deepEqual(matchSeeds(input.records.map(r=>[r.cells[0]]),['uid'],people),
    {matched:[['001'],['002']],missing:[['1']],duplicates:1,invalid:1});
  assert.throws(()=>readCsv('uid\n'));
  assert.throws(()=>readCsv('uid\n'+Array.from({length:501},(_,i)=>i).join('\n')),/500/);
});
test('seed matching rejects ambiguous identities and avoids joining composite keys with a delimiter',()=>{
  assert.deepEqual(matchSeeds([['001']],['uid'],[...people,people[0]]).missing,[['001']]);
  const a=member('a / b','c','0');
  assert.deepEqual(matchSeeds([['a','b / c'],['a / b','c']],['uid','level'],[a]).matched,[['a / b','c']]);
});
test('a seed mapping may differ from a profile mapping while the two compared profiles must agree',()=>{
  const imported={...source,mapping_version:{...version,id:'csv'}};
  assert.equal(sameUsers(source,imported),true);
  assert.equal(compatible(source,imported),false);
  assert.equal(compatible(source,{...source,version:{...version,id:'next'}}),true);
  assert.equal(sameUsers(source,{...source,consumer_namespace:'other'}),false);
  assert.equal(sameUsers(source,{...source,identity_fields:['phone']}),false);
});
test('comparison ignores identifiers, sensitive fields, unaligned amounts, and double weighting by default',()=>{
  const choices=compareChoices(source,source,people);
  assert.deepEqual(choices.map(c=>c.field_id),['spend','level','tag:1']);
  assert.deepEqual(choices.filter(c=>c.enabled).map(c=>c.weight),['4','1']);
  assert.equal(choices[0].range_max,'358');
  assert.equal(choices[0].range_min,'0');
  assert.equal(compareChoices(source,source,[people[0],member('003','白银','140','USD')]).some(c=>c.field_id==='spend'),false);
});
test('CSV writer preserves exact values in API uploads and guards formulas in spreadsheet exports',()=>{
  const values=[['uid'],['=1+2'],['a",b'],['01234']];
  assert.deepEqual(readCsv(csvText(values)).records.map(r=>r.cells),values.slice(1));
  assert.match(csvText(values,true),/'=1\+2/);
  assert.match(csvText(values,true),/'01234/);
});
test('only selected rows go into the downloadable list in rank order',()=>{
  const report={rows:[{rank:null,disposition:'excluded_seed'},{rank:2,disposition:'selected'},{rank:1,disposition:'selected'},{rank:null,disposition:'below_threshold'}]} as LookReport;
  assert.deepEqual(selectedRows(report).map(r=>r.rank),[1,2]);
});
test('TikTok file includes only the chosen identifier after normalization and deduplication',()=>{
  const text='Email,memo\n'+Array.from({length:tkMinimum},(_,i)=>'A'+i+'@EXAMPLE.COM ,private').join('\n')+'\na0@example.com,duplicate\nU001,local';
  const output=checkFile(readCsv(text,true),0,'Email');
  assert.equal(output.values.length,1000);
  assert.equal(output.values[0],'a0@example.com');
  assert.deepEqual(output.bad,[1003]);
  assert.equal(output.duplicates,1);
  assert.ok(output.values.every(v=>!v.includes('private')));
});
test('TikTok phone and mobile IDs reject store IDs and malformed numbers',()=>{
  const phone=checkFile(readCsv('Phone\n+1(202)555-0123\n+12025550123\n1234567\nU001',true),0,'Phone');
  assert.deepEqual(phone,{values:['+12025550123'],duplicates:1,bad:[4,5]});
  const maid=checkFile(readCsv('MAID\n00000000-0000-0000-0000-000000000000\nE3DF456A-56F8-4EF0-A59F-899C78D5F2E2',true),0,'MAID');
  assert.deepEqual(maid.bad,[2]);
  assert.deepEqual(maid.values,['e3df456a-56f8-4ef0-a59f-899c78d5f2e2']);
});
test('TikTok checklist includes manual upload only for a file and makes inclusion and region explicit',()=>{
  const p:Plan={source:'复购客',fileCount:null,scale:'BALANCED',region:'美国',os:'iOS',placement:'TikTok',includeSource:false,name:'相似复购客',created:'',id:'',audience:'',reach:''};
  assert.equal(planSteps(p).length,3);
  assert.match(planSteps(p)[1],/美国 · TikTok · iOS · 均衡 · 排除种子用户/);
  assert.match(planSteps({...p,fileCount:1000})[0],/上传已下载的 1000 条标识/);
  assert.match(planSteps({...p,includeSource:true})[1],/包含种子用户/);
});
