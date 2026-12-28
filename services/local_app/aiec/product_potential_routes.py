"""Local setup/declarations and original asynchronous product-potential contract."""
import json
from fastapi import Request
from .product_potential import ProductPotential
from .product_potential_compute import COLUMNS,METHOD,WARNING
from .store import Failure,encode,digest

def register_product_potential_routes(app,http):
    library=ProductPotential(http.store,http.contracts);library.initialize();store=http.store
    @app.get('/local/workspaces/{w}/product-potential/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            can=bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone())
            return http.envelope(w,dict(method=METHOD,columns=list(COLUMNS),maximum_records=500,can_write=can,warning=WARNING))
    @app.put('/local/workspaces/{w}/product-potential/{kind}/{identifier}')
    async def save(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[])
        if kind not in ['products','policies']:raise Failure(404,'准备类型不存在。','not_found')
        name='product' if kind=='products' else 'policy';p=await http.json_body(request);op='savePotential:'+name+':'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare');row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:library.version(db,actor,w,json.loads(row[0])['version'],name)
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,library.save(db,actor,w,name,identifier,p)),guard)
        return http.envelope(w,v)
    @app.get('/local/workspaces/{w}/product-potential/{kind}/{identifier}')
    def read(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w)
            if kind=='results':v=library.read(db,actor,w,identifier)
            elif kind=='costs':
                value,_=store.object(db,w,identifier,'profit_scenario');v=library.object(db,actor,w,value['version'],'profit_scenario')
            elif kind in ['products','policies']:
                name='product' if kind=='products' else 'policy';ref=library.head(db,w,name,identifier)
                if ref is None:raise Failure(404,'新品或评分规则不存在。','not_found')
                v=library.version(db,actor,w,ref,name)
            else:raise Failure(404,'评分资源不存在。','not_found')
            return http.envelope(w,v)
    @app.post('/local/workspaces/{w}/product-potential/sources')
    async def source(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);key=request.headers.get('Idempotency-Key');op='declarePotentialSource'
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare')
            if not isinstance(p,dict) or 'source_version' not in p:raise Failure(422,'请选择原始快照。')
            library.object(db,actor,w,p['source_version'],'dataset')
            old=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if old:v=json.loads(old[0]);library.source(db,actor,w,v['version'],v['role'])
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,library.declare_source(db,actor,w,p)),guard)
        return http.envelope(w,v)
    @app.post('/v1/workspaces/{w}/product-potential:score')
    async def score(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'scoreProductPotential');key=request.headers.get('Idempotency-Key');op='scoreProductPotential'
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare');library.prepare(db,actor,w,p)
            row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:library.guard_job(db,actor,w,json.loads(row[0]))
        status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,library.submit(db,actor,w,p)),guard)
        return http.reply(op,status,w,v)
    @app.post('/local/workspaces/{w}/product-potential/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原操作、标识与完整输入。')
        op=p['operation']
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            if op=='scoreProductPotential':http.contracts.input(op,p['payload'])
            elif op.startswith(('cancelJob:','retryJob:')):
                name,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload']);original,current=store.job(db,w,identifier)
                if current['operation_id']!='scoreProductPotential':raise Failure(404,'评分任务不可访问。','not_found')
            else:raise Failure(422,'此入口只核对评分和其任务控制。')
            row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应其他输入。','idempotency_conflict')
                value=json.loads(row['reply']);library.guard_job(db,actor,w,value);return http.envelope(w,dict(state='recorded',value=value))
            if op=='scoreProductPotential':
                ctx=library.prepare(db,actor,w,p['payload'],False,False)
                stale=any(library.head(db,w,kind,ctx[k]['logical_id'])!=ctx[k]['version'] for kind,k in [('product','product'),('policy','policy')])
                from .product_potential import implementation
                if stale or not ctx['policy']['definition']['active'] or ctx['policy']['engine']!=implementation():return http.envelope(w,dict(state='not_recorded_stale_input',value=None))
            elif current['revision']!=p['payload']['expected_revision']:return http.envelope(w,dict(state='not_recorded_stale_input',value=None))
            return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
    @app.get('/local/workspaces/{w}/product-potential/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if resource not in ['products','policies','sources','costs','jobs','results'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'评分分页或资源无效。')
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            if resource in ['products','policies']:refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM potential_heads WHERE workspace=? AND kind=? ORDER BY id',(w,'product' if resource=='products' else 'policy'))]
            elif resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='scoreProductPotential' ORDER BY created DESC,id DESC",(w,))]
            else:refs=[json.loads(r[0])['version'] for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(w,{'sources':'potential_source','costs':'profit_scenario','results':'potential_result'}[resource]))]
            page=store.page(db,actor,w,encode(dict(resource='potential:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource in ['products','policies']:v=library.version(db,actor,w,ref,'product' if resource=='products' else 'policy')
                elif resource=='jobs':v=library.guard_job(db,actor,w,ref)
                elif resource=='results':v=library.read(db,actor,w,ref['id'])
                elif resource=='costs':v=library.object(db,actor,w,ref,'profit_scenario')
                else:
                    v=library.object(db,actor,w,ref,'potential_source');_,raw=library.source(db,actor,w,ref,v['role']);v=dict(v,name=raw['snapshot']['name'],records=len(raw['records']))
                items.append(v)
            page['items']=items;return http.envelope(w,page)
    return library
