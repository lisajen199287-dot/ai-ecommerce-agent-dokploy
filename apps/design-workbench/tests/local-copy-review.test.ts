import {test} from 'node:test';
import assert from 'node:assert/strict';
import {starterDictionary,dictionaryProblem,dictionaryChanged,reviewSegments,verifyAutomaticReview,automaticReviewForSelection,type ReviewFinding,type ReviewRecord} from '../src/local-copy-review.ts';
import type {CopyRead} from '../src/local-copy.ts';
const finding=(start:number,end:number):ReviewFinding=>({code:'term',message:'Risk',severity:'review',evidence:[{field:'headline',position:{start,end,offset_unit:'utf16_code_unit'}}]});
test('Automatic results cannot highlight a different copy or an unbound review version',()=>{
 const version={id:'copy',revision:1,sha256:'a'.repeat(64)},ref={id:'review',revision:1,sha256:'b'.repeat(64)};
 const copy={copy:{version},automatic_review:ref} as CopyRead;
 const record={version:ref,result:{data:{review:{content_version:version}}}} as ReviewRecord;
 assert.equal(verifyAutomaticReview(copy,record),record);
 assert.throws(()=>verifyAutomaticReview({...copy,automatic_review:{...ref,sha256:'c'.repeat(64)}},record));
 assert.throws(()=>verifyAutomaticReview({...copy,copy:{...copy.copy,version:{...version,id:'other-copy'}}},record));
 assert.throws(()=>verifyAutomaticReview({...copy,automatic_review:undefined},record));
});
test('Changing selected copy hides an earlier automatic result before the next effect runs',()=>{
 const version={id:'old',revision:1,sha256:'a'.repeat(64)},ref={id:'review',revision:1,sha256:'b'.repeat(64)};
 const old={copy:{version,headline:'Long previous risky wording'},automatic_review:ref} as CopyRead;
 const result={version:ref,result:{data:{review:{content_version:version,findings:[finding(0,20)]}}}} as ReviewRecord;
 const next={copy:{version:{...version,id:'next'},headline:'Safe'},automatic_review:{...ref,id:'new-review'}} as CopyRead;
 assert.equal(automaticReviewForSelection(old,result),result);
 assert.equal(automaticReviewForSelection(next,result),null);
 assert.equal(automaticReviewForSelection(null,result),null);
 assert.equal(automaticReviewForSelection(next,null),null);
});
test('Review highlights use UTF16 offsets and preserve emoji and overlapping text exactly',()=>{
 const text='😀 aaa',segments=reviewSegments(text,[finding(3,5),finding(4,6)],'headline');assert.deepEqual(segments,[{text:'😀 ',hit:false},{text:'aaa',hit:true}]);assert.equal(segments.map(v=>v.text).join(''),text);assert.deepEqual(reviewSegments(text,[],'headline'),[{text,hit:false}]);assert.throws(()=>reviewSegments(text,[finding(3,99)],'headline'));
});
test('Dictionary form preserves literal terms and rejects invalid or repeated entries',()=>{
 const d=starterDictionary();assert.equal(dictionaryProblem(d),'');d.definition.entries[0].term='a.b';assert.equal(dictionaryProblem(d),'');d.definition.entries.push({...d.definition.entries[0],term:'A.B'});assert.match(dictionaryProblem(d),/重复/);d.definition.entries.pop();d.definition.entries[0].language='en_US';assert.match(dictionaryProblem(d),/第1项/);
});
test('Restoring server-sorted dictionary keys does not falsely invalidate a saved check',()=>{
 const d=starterDictionary();const ref={id:'d',revision:1,sha256:'f'.repeat(64)};d.expected=ref;
 const entry={...d.definition.entries[0]};const saved={definition:{version:ref,name:d.name,definition:{entries:[{reason:entry.reason,case_sensitive:entry.case_sensitive,level:entry.level,language:entry.language,term:entry.term}],kind:'review_dictionary' as const}},head:{policy_id:'d',latest_definition_version:ref}};
 assert.equal(dictionaryChanged(d,saved),false);d.definition.entries[0].reason='Changed';assert.equal(dictionaryChanged(d,saved),true);d.definition.entries[0].reason=entry.reason;d.expected={...ref,revision:2};assert.equal(dictionaryChanged(d,saved),true);
});
