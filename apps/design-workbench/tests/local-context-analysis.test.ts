import test from 'node:test';
import assert from 'node:assert/strict';
import {contextMentionSource,type ContextMention} from '../src/local-context-analysis.ts';
import type {SupportMessage} from '../src/local-support';

const message={id:'original',visibility:'public',text:'😀 phone red'} as SupportMessage;
const mention={message_id:'original',kind:'product',text:'phone',position:{start:3,end:8,offset_unit:'utf16_code_unit'}} as ContextMention;

test('实体跳转绑定同一条公开原话与精确UTF16位置，emoji不导致错位',()=>{
 assert.equal(contextMentionSource([message],mention),message);
 assert.equal(contextMentionSource([message],{...mention,position:{...mention.position,start:2,end:7}}),null);
 assert.equal(contextMentionSource([message],{...mention,message_id:'another'}),null);
 assert.equal(contextMentionSource([{...message,visibility:'internal'}],mention),null);
 assert.equal(contextMentionSource([message],{...mention,text:'tablet'}),null);
});

test('缺失、越界和截断代理对不生成可点击来源',()=>{
 assert.equal(contextMentionSource([],mention),null);
 for(const position of [{start:0,end:1},{start:1,end:2},{start:0,end:999},{start:-1,end:2},{start:3.5,end:8}]){
  const text=message.text.slice(position.start,position.end);
  assert.equal(contextMentionSource([message],{...mention,text,position:{...position,offset_unit:'utf16_code_unit'}}),null);
 }
});
