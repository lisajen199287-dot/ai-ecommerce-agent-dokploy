"""Collection activation, original asynchronous command, plan and observation views."""
import json
from fastapi import Request
from .competitor_collections import CompetitorCollections
from .product_pages import PageReader
from .store import Failure, digest, encode


def register_competitor_collection_routes(app,http,profile_path=None):
    library=CompetitorCollections(http.store,http.contracts,PageReader(profile_path));library.initialize();store=http.store

    @app.get('/local/workspaces/{workspace}/competitor-collections/{identifier}/plan')
    def plan(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);library.monitors.current(db,actor,workspace,identifier)
            value=library.plan(db,workspace,identifier)
            if value:library.policy(db,actor,workspace,value['policy_version'])
            return http.envelope(workspace,dict(plan=value))

    @app.put('/local/workspaces/{workspace}/competitor-collections/{identifier}/activation')
    async def activate(workspace:str,identifier:str,request:Request):
        http.query(request,[]);payload=await http.json_body(request);operation='localCompetitorCollectionActivation:'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.monitors.access.guard(db,actor,workspace,'policy.execute')
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            if cached:
                old=json.loads(cached[0]);policy=library.policy(db,actor,workspace,old['policy_version']);current=library.plan(db,workspace,policy['monitor_id'])
                if not current or current['policy_version']!=old['policy_version']:raise Failure(409,'旧激活回执已被更新控制替代。','version_conflict')
        status,value=store.command(http.token(request),workspace,operation,key,payload,lambda db,actor:(200,library.activate(db,actor,workspace,identifier,payload)),guard)
        return http.envelope(workspace,value)

    @app.post('/v1/workspaces/{workspace}/competitor-collections')
    async def collect(workspace:str,request:Request):
        http.query(request,[]);operation='collectCompetitorData';payload=await http.body(request,operation)
        status,value=store.command(http.token(request),workspace,operation,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(202,library.submit(db,actor,workspace,payload)),lambda db,actor:library.prepare(db,actor,workspace,payload))
        return http.reply(operation,status,workspace,value)

    @app.get('/local/workspaces/{workspace}/competitor-collections/snapshots/{identifier}')
    def snapshot(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:return http.envelope(workspace,library.read(db,http.access(db,request,workspace),workspace,identifier))

    @app.get('/local/workspaces/{workspace}/competitor-collections/{identifier}/runs')
    def runs(workspace:str,identifier:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'采集记录分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);library.monitors.current(db,actor,workspace,identifier)
            records=[]
            for row in db.execute('SELECT r.*,j.body AS jobbody FROM competitor_collection_runs r JOIN jobs j ON j.id=r.job WHERE r.workspace=? ORDER BY j.created DESC,j.id DESC',(workspace,)):
                policy,_=store.object(db,workspace,row['policy'],'competitor_collection_policy')
                if policy['monitor_id']==identifier:records.append(dict(job=json.loads(row['jobbody']),policy_version=policy['version'],slot=row['slot'],attempt=row['attempt']))
            page=store.page(db,actor,workspace,encode(dict(resource='competitor-runs',monitor=identifier,limit=limit)),records,dict(id=identifier,revision=1,sha256=digest(records)),limit,cursor)
            for record in page['items']:
                library.policy(db,actor,workspace,record['policy_version'])
                if record['job']['output_version']:library.read(db,actor,workspace,record['job']['output_version']['id'])
            return http.envelope(workspace,page)
    return library
