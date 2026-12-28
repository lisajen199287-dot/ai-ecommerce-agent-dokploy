"""Original risk detection/event/change APIs and explicit local source/monitor controls."""
import json
from fastapi import Request
from .risk_news import RiskNewsReader,SCHEMA
from .supply_risks import SupplyRisks,ENGINE
from .risk_plans import RiskPlans
from .store import Failure,digest,encode

def register_supply_risk_routes(app,http,notifications,reader=None):
    store=http.store;lib=SupplyRisks(store,http.contracts,reader=reader,notifications=notifications);lib.initialize();plans=RiskPlans(lib)
    @app.get('/local/workspaces/{workspace}/supply-risks/setup')
    def setup(workspace:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);access=lib.access.setup(db,actor,workspace)
            return http.envelope(workspace,dict(access,engine=ENGINE,source_schema=SCHEMA,maximum_news=200,semantic_news_classification=False,notification_recipient=actor))
    @app.put('/local/workspaces/{workspace}/supply-risks/sources/{identifier}')
    @app.put('/local/workspaces/{workspace}/supply-risks/monitors/{identifier}')
    @app.post('/local/workspaces/{workspace}/supply-risks/monitors/{identifier}/resume')
    @app.post('/local/workspaces/{workspace}/supply-risks/events/{identifier}/acknowledge')
    async def mutate(workspace:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);path=request.url.path;operation='localRisk:'+path;key=request.headers.get('Idempotency-Key')
        def action(db,actor):
            if '/sources/' in path:return 200,lib.save_source(db,actor,workspace,identifier,p)
            if path.endswith('/resume'):return 200,plans.resume(db,actor,workspace,identifier,p)
            if path.endswith('/acknowledge'):return 200,lib.acknowledge(db,actor,workspace,identifier,p)
            return 200,lib.save_monitor(db,actor,workspace,identifier,p)
        def guard(db,actor):
            lib.guard(db,actor,workspace,'policy.execute')
            old=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            if old:
                v=json.loads(old[0])
                if '/sources/' in path:lib.source(db,actor,workspace,v['version'])
                elif path.endswith('/acknowledge'):lib.event_core(db,actor,workspace,identifier,v['version']['revision'],v['version'])
                elif path.endswith('/resume'):lib.monitor(db,actor,workspace,v['monitor_version'])
                else:lib.monitor(db,actor,workspace,v['version'])
        _,value=store.command(http.token(request),workspace,operation,key,p,action,guard);return http.envelope(workspace,value)
    @app.post('/local/workspaces/{workspace}/supply-risks/snapshots')
    async def capture(workspace:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'source_version'}:raise Failure(422,'读取风险资讯需固定来源版本。')
        http.contracts.definition('common.schema.json','VersionRef',p['source_version']);key=request.headers.get('Idempotency-Key');operation='captureRiskNews'
        # Validate command key before any external GET; capture itself is read-only.
        if not isinstance(key,str) or not 1<=len(key)<=200:raise Failure(422,'需明确幂等命令键。')
        with store.connection() as db:
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace,'policy.execute')
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            if not cached:lib.capture_context(db,actor,workspace,p['source_version'])
        captured=lib.capture(actor,workspace,p['source_version']) if not cached else None
        def guard(db,actor):
            lib.guard(db,actor,workspace,'policy.execute')
            if cached:lib.snapshot(db,actor,workspace,json.loads(cached[0])['version'])
            else:lib.capture_context(db,actor,workspace,p['source_version'])
        _,v=store.command(http.token(request),workspace,operation,key,p,lambda db,actor:(200,lib.publish_news(db,actor,workspace,p['source_version'],captured)),guard);return http.envelope(workspace,v)
    @app.post('/v1/workspaces/{workspace}/supply-chain-risks:detect')
    async def detect(workspace:str,request:Request):
        http.query(request,[]);p=await http.body(request,'detectSupplyChainRisks')
        _,job=store.command(http.token(request),workspace,'detectSupplyChainRisks',request.headers.get('Idempotency-Key'),p,lambda db,actor:(202,store.new_job(db,actor,workspace,'detectSupplyChainRisks',p,lib.prepare(db,actor,workspace,p)['refs'])),lambda db,actor:lib.prepare(db,actor,workspace,p))
        return http.reply('detectSupplyChainRisks',202,workspace,job)
    @app.get('/v1/workspaces/{workspace}/supply-chain-risks/{identifier}')
    @app.get('/v1/workspaces/{workspace}/supply-chain-risks/{identifier}/changes')
    def event(workspace:str,identifier:str,request:Request,version:int|None=None,limit:int=20,cursor:str|None=None):
        changes=request.url.path.endswith('/changes');http.query(request,['version','limit','cursor'] if changes else ['version'])
        if version is not None and version<1 or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'风险事件版本或分页范围无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace)
            v=lib.history(db,actor,workspace,identifier,version,limit,cursor) if changes else lib.project_event(db,actor,workspace,identifier,version)
            return http.reply('listRiskEventChanges' if changes else 'getRiskEvent',200,workspace,v)
    @app.get('/local/workspaces/{workspace}/supply-risks/sources/{identifier}')
    @app.get('/local/workspaces/{workspace}/supply-risks/monitors/{identifier}')
    @app.get('/local/workspaces/{workspace}/supply-risks/snapshots/{identifier}')
    @app.get('/local/workspaces/{workspace}/supply-risks/results/{identifier}')
    def detail(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace);path=request.url.path
            if '/monitors/' in path:
                row=db.execute('SELECT ref FROM risk_monitor_heads WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
                if not row:raise Failure(404,'风险监控不可访问。','not_found')
                v=dict(monitor=lib.monitor(db,actor,workspace,json.loads(row[0])),plan=plans.get(db,workspace,identifier)[1])
            elif '/sources/' in path:
                row=db.execute('SELECT ref FROM risk_source_heads WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
                if not row:raise Failure(404,'风险来源不可访问。','not_found')
                v=lib.source(db,actor,workspace,json.loads(row[0]))
            else:
                kind='risk_detection' if '/results/' in path else 'risk_news_snapshot';value,_=store.object(db,workspace,identifier,kind)
                v=lib.result(db,actor,workspace,value['version']) if kind=='risk_detection' else lib.snapshot(db,actor,workspace,value['version'])
            return http.envelope(workspace,v)
    @app.get('/local/workspaces/{workspace}/supply-risks/sources')
    @app.get('/local/workspaces/{workspace}/supply-risks/monitors')
    @app.get('/local/workspaces/{workspace}/supply-risks/snapshots')
    @app.get('/local/workspaces/{workspace}/supply-risks/events')
    @app.get('/local/workspaces/{workspace}/supply-risks/results')
    def listing(workspace:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'风险列表分页无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace);resource=request.url.path.rsplit('/',1)[-1]
            table={'sources':'risk_source_heads','monitors':'risk_monitor_heads','events':'risk_event_heads','snapshots':'risk_news_publications'}.get(resource)
            ids=[json.loads(r[0]) for r in db.execute('SELECT ref FROM '+table+' WHERE workspace=? ORDER BY rowid DESC',(workspace,))] if table else [json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='risk_detection' ORDER BY created DESC,id DESC",(workspace,))]
            page=store.page(db,actor,workspace,encode(dict(resource='supply_risks:'+resource,limit=limit)),ids,dict(id=workspace,revision=1,sha256=digest(ids)),limit,cursor)
            def read(ref):
                if resource=='sources':return lib.source(db,actor,workspace,ref)
                if resource=='monitors':
                    m=lib.monitor(db,actor,workspace,ref);return dict(monitor=m,plan=plans.get(db,workspace,m['monitor_id'])[1])
                if resource=='events':return lib.project_event(db,actor,workspace,ref['id'],ref['revision'])
                if resource=='snapshots':return lib.snapshot(db,actor,workspace,ref)
                return lib.result(db,actor,workspace,ref)
            page['items']=[read(ref) for ref in page['items']];return http.envelope(workspace,page)
    return lib
