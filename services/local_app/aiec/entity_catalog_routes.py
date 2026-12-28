"""Literal reference catalogs; neural extraction uses its distinct versioned workflow."""
import json
from fastapi import Request
from .entity_catalogs import EntityCatalogs,ENGINE
from .store import Failure,encode,digest

def register_entity_catalog_routes(app,support,http):
    lib=EntityCatalogs(support);lib.initialize();store=http.store
    @app.put('/local/workspaces/{workspace}/support/entities/catalogs/{identifier}')
    async def save(workspace:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);operation='saveEntityCatalog:'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,workspace,True)
            row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            if row:lib.read(db,actor,workspace,json.loads(row[0])['version'])
        _,v=store.command(http.token(request),workspace,operation,key,p,lambda db,actor:(200,lib.save(db,actor,workspace,identifier,p)),guard)
        return http.envelope(workspace,v)
    @app.get('/local/workspaces/{workspace}/support/entities/catalogs/{identifier}')
    def read(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');return http.envelope(workspace,lib.current(db,http.access(db,request,workspace),workspace,identifier))
    @app.post('/local/workspaces/{workspace}/support/entities/catalogs/{identifier}/preview')
    async def preview(workspace:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'catalog_version','text'}:raise Failure(422,'匹配预览需固定词表和明确原话。')
        with store.connection() as db:
            db.execute('BEGIN')
            actor=http.access(db,request,workspace);value=lib.read(db,actor,workspace,p['catalog_version'],True)
            if value['catalog_id']!=identifier:raise Failure(422,'参考版本不属于所选词表。')
            return http.envelope(workspace,lib.match(db,actor,workspace,p['catalog_version'],p['text']))
    @app.get('/local/workspaces/{workspace}/support/entities/catalogs')
    @app.get('/local/workspaces/{workspace}/support/entities/catalogs/{identifier}/versions')
    def listing(workspace:str,request:Request,identifier:str|None=None,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'参考词表分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace)
            if identifier:
                lib.current(db,actor,workspace,identifier)
                refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='entity_reference_catalog' AND json_extract(body,'$.catalog_id')=? ORDER BY json_extract(body,'$.version.revision') DESC",(workspace,identifier))]
            else:refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM entity_catalog_heads WHERE workspace=? ORDER BY id',(workspace,))]
            page=store.page(db,actor,workspace,encode(dict(resource='entity_reference_catalogs',identifier=identifier,limit=limit)),refs,dict(id=workspace,revision=1,sha256=digest(refs)),limit,cursor);page['items']=[lib.read(db,actor,workspace,ref) for ref in page['items']]
            return http.envelope(workspace,page)
    @app.get('/local/workspaces/{workspace}/support/entities/setup')
    def setup(workspace:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN')
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace)
            can=bool(db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1",(actor,workspace)).fetchone()) and bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,workspace)).fetchone())
            state=db.execute("SELECT value FROM settings WHERE key='entity_runtime'").fetchone()
            neural=bool(state and json.loads(state[0])['enabled'])
            return http.envelope(workspace,dict(method=ENGINE,can_write=can,neural_extraction='available_separate_evaluation_workflow' if neural else 'not_configured',model_quality='optimization_deferred_by_user',reference_matching='literal_aliases_only',business_identity_verified=False,maximum_entries=500,maximum_aliases=5000))
    return lib
