import {test} from 'node:test';
import assert from 'node:assert/strict';
import {bindProfileKnowledge,currentTagKnowledge,type TagKnowledge} from '../src/local-tag-knowledge.ts';
import type {ProfileInput} from '../src/local-profiles.ts';
const source={id:'source',revision:1,sha256:'a'},version={id:'knowledge',revision:2,sha256:'b'};
const value={knowledge:{version,snapshot_version:source},head:{archived:false,current_version:version}} as TagKnowledge;
const input={tag_versions:[source],behavior_versions:[],calculation_mode:'evaluation',purpose:'analytics'} as unknown as ProfileInput;
test('A selected library must be read and bound to the exact tag dataset before profile submission',()=>{
 assert.equal(bindProfileKnowledge(input,'',null),input);
 assert.throws(()=>bindProfileKnowledge(input,'knowledge',null),/读取/);
 assert.deepEqual(bindProfileKnowledge(input,'knowledge',value),{...input,tag_knowledge_version:version});
 assert.throws(()=>bindProfileKnowledge({...input,tag_versions:[{...source,sha256:'changed'}]},'knowledge',value),/标签来源/);
 assert.throws(()=>bindProfileKnowledge({...input,tag_versions:[source,source]},'knowledge',value),/标签来源/);
});
test('Archived or superseded knowledge cannot silently become the current profile input',()=>{
 assert.equal(currentTagKnowledge(value),value);
 assert.throws(()=>currentTagKnowledge({...value,head:{...value.head,archived:true}}),/归档/);
 assert.throws(()=>currentTagKnowledge({...value,head:{...value.head,current_version:{...version,revision:3}}}),/新版本/);
 assert.throws(()=>bindProfileKnowledge(input,'other-library',value),/核对/);
});
