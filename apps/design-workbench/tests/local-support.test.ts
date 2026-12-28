import test from 'node:test';
import assert from 'node:assert/strict';
import {sourceQuote,sameSupportVersion,supportFixture,type SupportSetup,type SupportMessage} from '../src/local-support.ts';
const version={id:'version',revision:1,sha256:'a'.repeat(64)};
const setup:SupportSetup={evaluation_only:true,zendesk_vendor_verified:false,meaning:'fictional',fixture_adapter:{adapter_id:'adapter',bindings:[{workspace_id:'A',connection_id:'connectionA',account_id:'accountA'}]}};
test('客服消息保留原话、前导零编号与发生时间，连接只取当前空间登记',()=>{
 const p=supportFixture('A','conversation',setup,null,'🙂  ORD-0001\n原话  ','consumer','public','0000009','2026-10-30T01:00:00Z');
 assert.equal(p.ingestion.messages[0].text,'🙂  ORD-0001\n原话  ');assert.equal(p.ingestion.messages[0].external.external_id,'0000009');assert.equal(p.ingestion.messages[0].external.account_id,'accountA');assert.equal(p.ingestion.messages[0].source_event_id,'fixture-event-0000009');assert.equal(p.ingestion.expected_version,null);
 assert.throws(()=>supportFixture('B','conversation',setup,null,'原话','consumer','public','m','2026-10-30T01:00:00Z'));
});
test('原话定位使用Unicode码点，拒绝内部备注及错误位置引用',()=>{
 const m={id:'m',visibility:'public',text:'🙂 ORD-0001 原话'} as SupportMessage;
 const e={type:'order_reference',value:'ORD-0001',message_id:'m',start:2,end:10,offset_unit:'unicode_codepoint',ownership:'unverified',ambiguous_reference:false};
 assert.equal(sourceQuote([m],e),m);assert.equal(sourceQuote([m],{...e,start:3}),null);assert.equal(sourceQuote([{...m,visibility:'internal'}],e),null);
});
test('客服草稿版本判定核对修订与摘要，同一ID也不能代替旧上下文',()=>{
 assert.equal(sameSupportVersion(version,{...version}),true);assert.equal(sameSupportVersion(version,{...version,revision:2}),false);assert.equal(sameSupportVersion(version,{...version,sha256:'b'.repeat(64)}),false);assert.equal(sameSupportVersion(null,version),false);
});
