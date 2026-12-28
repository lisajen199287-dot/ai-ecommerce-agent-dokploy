"""Original configuration command and local version/history views."""
import json
from fastapi import Request
from .competitor_monitors import CompetitorMonitors
from .store import Failure


def register_competitor_monitor_routes(app,http):
    library=CompetitorMonitors(http.store,http.contracts);library.initialize()
    store=http.store
    @app.get('/local/workspaces/{workspace}/competitor-monitors/setup')
    def setup(workspace:str,request:Request):
        http.query(request,[])
        with store.connection() as db:return http.envelope(workspace,library.setup(db,http.access(db,request,workspace),workspace))

    @app.get('/local/workspaces/{workspace}/competitor-monitors')
    @app.get('/local/workspaces/{workspace}/competitor-monitors/{identifier}/history')
    def listing(workspace:str,request:Request,identifier:str|None=None,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'监控配置分页参数无效。')
        with store.transaction() as db:return http.envelope(workspace,library.listing(db,http.access(db,request,workspace),workspace,limit,cursor,identifier))

    @app.get('/local/workspaces/{workspace}/competitor-monitors/versions/{identifier}')
    def version(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);value=store.object(db,workspace,identifier,'competitor_monitor')[0]
            return http.envelope(workspace,library.read(db,actor,workspace,value['version']))

    @app.get('/local/workspaces/{workspace}/competitor-monitors/{identifier}')
    def current(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:return http.envelope(workspace,library.current(db,http.access(db,request,workspace),workspace,identifier))

    @app.put('/v1/workspaces/{workspace}/competitor-monitors/{identifier}')
    async def save(workspace:str,identifier:str,request:Request):
        operation='configureCompetitorMonitor';http.query(request,[]);payload=await http.body(request,operation);key=request.headers.get('Idempotency-Key')
        def check(db,actor):
            library.guard(db,actor,workspace,True)
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation+':'+identifier,key)).fetchone()
            if cached:library.read(db,actor,workspace,json.loads(cached[0])['data']['configuration_version'])
        status,value=store.command(http.token(request),workspace,operation+':'+identifier,key,payload,
            lambda db,actor:(200,library.save(db,actor,workspace,identifier,payload)),check)
        return http.reply(operation,status,workspace,value)
    return library
