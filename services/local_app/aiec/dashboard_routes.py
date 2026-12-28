"""Original dashboard save command and local source/metric/version reads."""
import json
from fastapi import Request
from .dashboards import Dashboards
from .store import Failure, digest, encode


def register_dashboard_routes(app,http):
    library=Dashboards(http.store,http.contracts);library.initialize();store=http.store

    @app.get('/local/workspaces/{workspace}/dashboards/sources')
    def sources(workspace:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'看板来源分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);library.guard(db,actor,workspace)
            refs=[json.loads(row[0])['version'] for row in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='dataset' ORDER BY created DESC,id DESC",(workspace,))]
            page=store.page(db,actor,workspace,encode(dict(resource='dashboard-sources',limit=limit)),refs,dict(id=workspace,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                library.lineage(db,actor,workspace,[ref]);value,_=store.object(db,workspace,ref['id'],'dataset',ref);snapshot=value['snapshot']
                items.append(dict(version=ref,name=snapshot['name'],fields=snapshot['fields'],records=len(value['records']),origin=store.origin(db,workspace,ref['id']),state=snapshot['state']))
            page['items']=items;return http.envelope(workspace,page)

    @app.post('/local/workspaces/{workspace}/dashboards/metrics')
    async def create_metric(workspace:str,request:Request):
        http.query(request,[]);payload=await http.json_body(request);http.contracts.definition('local-dashboard.schema.json','MetricInput',payload);operation='localCreateDashboardMetric';key=request.headers.get('Idempotency-Key')
        def check(db,actor):
            library.guard(db,actor,workspace,True);library.lineage(db,actor,workspace,[payload['source_version']])
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            if cached:library.metric(db,actor,workspace,json.loads(cached[0])['metric_version'])
        _,result=store.command(http.token(request),workspace,operation,key,payload,
            lambda db,actor:(200,library.create_metric(db,actor,workspace,payload)),check,
            audit_target=lambda reply: reply['metric_version']['id'])
        return http.envelope(workspace,result)

    @app.get('/local/workspaces/{workspace}/dashboards/metrics')
    @app.get('/local/workspaces/{workspace}/dashboards')
    @app.get('/local/workspaces/{workspace}/dashboards/{identifier}/history')
    def listing(workspace:str,request:Request,identifier:str|None=None,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'看板分页参数无效。')
        with store.transaction() as db:return http.envelope(workspace,library.listing(db,http.access(db,request,workspace),workspace,'metrics' if request.url.path.endswith('/metrics') else 'boards',limit,cursor,identifier))

    @app.get('/local/workspaces/{workspace}/dashboards/versions/{identifier}')
    def version(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);value,_=store.object(db,workspace,identifier,'dashboard')
            return http.envelope(workspace,library.read(db,actor,workspace,value['version']))

    @app.get('/local/workspaces/{workspace}/dashboards/versions/{identifier}/trace')
    def trace(workspace: str, identifier: str, request: Request):
        http.query(request, [])
        with store.connection() as db:
            db.execute('BEGIN')
            actor = http.access(db, request, workspace)
            board, _ = store.object(db, workspace, identifier, 'dashboard')
            return http.envelope(workspace, library.trace(db, actor, workspace, board['version']))

    @app.get('/local/workspaces/{workspace}/dashboards/{identifier}')
    def current(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:return http.envelope(workspace,library.current(db,http.access(db,request,workspace),workspace,identifier))

    @app.put('/v1/workspaces/{workspace}/dashboards/{identifier}/versions')
    async def save(workspace:str,identifier:str,request:Request):
        http.query(request,[]);operation='saveDashboard';payload=await http.body(request,operation);key=request.headers.get('Idempotency-Key')
        def check(db,actor):
            library.guard(db,actor,workspace,True)
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation+':'+identifier,key)).fetchone()
            if cached:library.read(db,actor,workspace,json.loads(cached[0])['data']['dashboard_version'])
        status,result=store.command(http.token(request),workspace,operation+':'+identifier,key,payload,
            lambda db,actor:(200,library.save(db,actor,workspace,identifier,payload)),check,
            audit_target=lambda reply: reply['data']['dashboard_version']['id'])
        return http.reply(operation,status,workspace,result)
    return library
