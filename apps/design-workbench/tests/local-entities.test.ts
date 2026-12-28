import {test} from 'node:test';
import assert from 'node:assert/strict';
import {catalogPayload,catalogDraft,newCatalog,restoreCatalogDraft,restoreCatalogPending} from '../src/local-entities.ts';
const id='28dd8635-d76b-43bc-b0a9-fad86f971c03',row='faf1c3cf-39e3-4f71-900f-80378e081c34',w='931664e0-13dd-4ee1-b885-de66ef796802';
test('catalog aliases preserve literal whitespace, emoji, case and durable expected version',()=>{
 const d=newCatalog(id,row);d.name='参考🙂';d.rows[0].name='Cedar';d.rows[0].aliases='Cedar\n CEDAR ';
 const p=catalogPayload(d,true);assert.deepEqual(p.entries[0].aliases,['Cedar',' CEDAR ']);
 const ref={id:row,revision:3,sha256:'a'.repeat(64)};
 const restored=catalogDraft({catalog_id:id,name:d.name,active:false,entries:p.entries,version:ref,created_at:'2026-11-01T00:00:00Z'});
 assert.deepEqual(restoreCatalogDraft(JSON.stringify(restored)),restored);assert.equal(catalogPayload(restored,true).expected_version,ref);
 assert.throws(()=>catalogPayload(d,false),/确认/);
});
test('blank aliases use explicit canonical name; duplicate alias and empty name reject before send',()=>{
 const d=newCatalog(id,row);d.name='词表';d.rows[0].name='青禾';
 assert.deepEqual(catalogPayload(d,true).entries[0].aliases,['青禾']);
 d.rows[0].aliases='a\na';assert.throws(()=>catalogPayload(d,true),/重复/);
 d.rows[0].name='';assert.throws(()=>catalogPayload(d,true),/规范名称/);
});
test('unknown result recovery binds original path, workspace, body and key',()=>{
 const d=newCatalog(id,row);d.name='词表';d.rows[0].name='青禾';
 const p={path:'/local/workspaces/'+w+'/support/entities/catalogs/'+id,body:JSON.stringify(catalogPayload(d,true)),key:row};
 assert.deepEqual(restoreCatalogPending(JSON.stringify(p),w),p);
 assert.equal(restoreCatalogPending(JSON.stringify(p),'other'),null);
 assert.equal(restoreCatalogPending(JSON.stringify({...p,path:p.path+'/versions'}),w),null);
 assert.equal(restoreCatalogPending(JSON.stringify({...p,key:'changed'}),w),null);
 assert.equal(restoreCatalogPending('{',w),null);
});
test('corrupt restored draft cannot introduce wrong kinds, duplicate IDs or unknown reference',()=>{
 const d=newCatalog(id,row);d.name='词表';d.rows[0].name='青禾';
 assert.equal(restoreCatalogDraft(JSON.stringify({...d,rows:[...d.rows,...d.rows]})),null);
 assert.equal(restoreCatalogDraft(JSON.stringify({...d,rows:[{...d.rows[0],kind:'__proto__'}]})),null);
 assert.equal(restoreCatalogDraft(JSON.stringify({...d,expected:{id,revision:0,sha256:'a'.repeat(64)}})),null);
});
