"""Original supply-demand command and explicit local source/rule/result preparation."""
import json
from fastapi import Request
from .supply_demand import SupplyDemand,WARNING
from .supply_demand_compute import FIELDS,METHOD
from .store import Failure,digest,encode

def register_supply_demand_routes(app,http):
    library=SupplyDemand(http.store,http.contracts);library.initialize();store=http.store
    @app.get('/local/workspaces/{w}/supply-demand/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            can=bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone())
            return http.envelope(w,dict(method=METHOD,fields=list(FIELDS),units=dict(demand='searches',supply='listings'),maximum_records=500,maximum_segments=250,maximum_active_jobs=5,can_write=can,forecast_use='traceable_context_only_no_unit_conversion',warning=WARNING))
    @app.put('/local/workspaces/{w}/supply-demand/algorithms/{identifier}')
    async def save(w:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);operation='saveSupplyDemandAlgorithm:'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare')
            row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,operation,key)).fetchone()
            if row:library.algorithm(db,actor,w,json.loads(row[0])['version'])
        _,v=store.command(http.token(request),w,operation,key,p,lambda db,actor:(200,library.save_algorithm(db,actor,w,identifier,p)),guard)
        return http.envelope(w,v)
    @app.get('/local/workspaces/{w}/supply-demand/algorithms/{identifier}')
    def read_algorithm(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read');row=db.execute('SELECT ref FROM supply_demand_algorithm_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone()
            if not row:raise Failure(404,'供需算法不可访问。','not_found')
            return http.envelope(w,library.algorithm(db,actor,w,json.loads(row[0])))
    @app.post('/local/workspaces/{w}/supply-demand/snapshots')
    async def derive(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);key=request.headers.get('Idempotency-Key');operation='deriveSupplyDemandMetric'
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare')
            if not isinstance(p,dict) or 'source_version' not in p:raise Failure(422,'请选择固定原始文档。')
            library.lineage(db,actor,w,[p['source_version']])
            old=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,operation,key)).fetchone()
            if old:library.lineage(db,actor,w,[json.loads(old[0])['snapshot']['version']])
        _,v=store.command(http.token(request),w,operation,key,p,lambda db,actor:(200,library.derive_metric(db,actor,w,p)),guard)
        return http.envelope(w,v)
    @app.post('/v1/workspaces/{w}/supply-demand:analyze')
    async def analyze(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'analyzeSupplyDemand');operation='analyzeSupplyDemand';key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare');library.prepare(db,actor,w,p)
            row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,operation,key)).fetchone()
            if row:library.guard_job(db,actor,w,json.loads(row[0]))
        status,v=store.command(http.token(request),w,operation,key,p,lambda db,actor:(202,library.submit(db,actor,w,p)),guard)
        return http.reply(operation,status,w,v)
    @app.post('/local/workspaces/{w}/supply-demand/commands:inspect')
    async def inspect_command(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需核对原操作、标识与完整原输入。')
        op=p['operation']
        # A writer barrier observes prior command commits before testing a fixed-version fence.
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            if op=='analyzeSupplyDemand':http.contracts.input(op,p['payload'])
            elif op.startswith(('cancelJob:','retryJob:')):
                name,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload'])
                original,current=store.job(db,w,identifier)
                if current['operation_id']!='analyzeSupplyDemand':raise Failure(404,'此供需操作不可访问。','not_found')
            else:raise Failure(422,'只能核对本供需提交或其任务控制。')
            row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应不同输入，请保留原提交核对。','idempotency_conflict')
                value=json.loads(row['reply'])
                if op=='analyzeSupplyDemand' or op.startswith('retryJob:'):library.guard_job(db,actor,w,value)
                return http.envelope(w,dict(state='recorded',value=value))
            if op=='analyzeSupplyDemand':
                ref=p['payload']['algorithm_version'];a=library.algorithm(db,actor,w,ref);head=db.execute('SELECT ref FROM supply_demand_algorithm_heads WHERE workspace=? AND id=?',(w,a['algorithm_id'])).fetchone()
                from .supply_demand import definition
                if json.loads(head[0])!=ref or not a['definition']['active'] or a['engine']!=definition():return http.envelope(w,dict(state='not_recorded_stale_algorithm',value=None))
            elif current['revision']!=p['payload']['expected_revision']:return http.envelope(w,dict(state='not_recorded_stale_revision',value=None))
            return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
    @app.get('/local/workspaces/{w}/supply-demand/results/{identifier}')
    def read_result(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');return http.envelope(w,library.read(db,http.access(db,request,w),w,identifier))
    @app.get('/local/workspaces/{w}/supply-demand/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if resource not in ['sources','forecasts','algorithms','results','jobs'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'供需列表或分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            if resource=='sources':refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.snapshot.kind')='metric' ORDER BY created DESC,id DESC",(w,))]
            elif resource=='forecasts':refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='forecast_report' ORDER BY created DESC,id DESC",(w,))]
            elif resource=='algorithms':refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM supply_demand_algorithm_heads WHERE workspace=? ORDER BY id',(w,))]
            elif resource=='results':refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='supply_demand_result' ORDER BY created DESC,id DESC",(w,))]
            else:refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='analyzeSupplyDemand' ORDER BY created DESC,id DESC",(w,))]
            page=store.page(db,actor,w,encode(dict(resource='supply_demand:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource=='sources':
                    library.lineage(db,actor,w,[ref]);v,_=library.object(db,w,ref,'dataset');s=v['snapshot'];items.append(dict(version=ref,name=v.get('supply_demand_source_name',s['name'])+' / '+('需求' if v.get('supply_demand_role')=='demand' else '供给'),fields=s['fields'],state=s['state'],records=len(v['records']),base_kind=s['base_kind'],origin=store.origin(db,w,ref['id']),role=v.get('supply_demand_role')))
                elif resource=='forecasts':items.append(library.forecast(db,actor,w,ref))
                elif resource=='algorithms':items.append(library.algorithm(db,actor,w,ref))
                elif resource=='results':items.append(library.read(db,actor,w,ref['id']))
                else:items.append(library.guard_job(db,actor,w,ref))
            page['items']=items;return http.envelope(w,page)
    return library
