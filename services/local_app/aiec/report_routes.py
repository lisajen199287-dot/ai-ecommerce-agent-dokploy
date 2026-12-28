"""Native report command, logical source publication and bounded history/plan reads."""
import json
from fastapi import Request
from .reports import Reports
from .store import Failure,digest,encode

def register_report_routes(app,http):
    lib=Reports(http.store,http.contracts);lib.initialize();store=http.store
    @app.get('/local/workspaces/{workspace}/reports/model')
    def model(workspace:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:return http.envelope(workspace,lib.model(db,http.access(db,request,workspace),workspace))
    @app.put('/local/workspaces/{workspace}/reports/sources/{identifier}')
    @app.post('/local/workspaces/{workspace}/reports/sources/{identifier}/publications')
    @app.post('/local/workspaces/{workspace}/reports/plans/{identifier}/pause')
    async def mutation(workspace:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);operation='localReport:'+request.url.path;key=request.headers.get('Idempotency-Key')
        publish=request.url.path.endswith('/publications');pause=request.url.path.endswith('/pause')
        def check(db,actor):
            lib.sources.boards.access.guard(db,actor,workspace,'policy.execute')
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            if cached and not pause:
                v=json.loads(cached[0])
                if publish:lib.sources.publication(db,actor,workspace,v['version'])
                else:lib.sources.source(db,actor,workspace,v['version'])
        action=lambda db,actor:(200,lib.pause(db,actor,workspace,identifier,p) if pause else lib.sources.publish(db,actor,workspace,identifier,p) if publish else lib.sources.save(db,actor,workspace,identifier,p))
        _,value=store.command(http.token(request),workspace,operation,key,p,action,check);return http.envelope(workspace,value)
    @app.post('/v1/workspaces/{workspace}/reports')
    async def generate(workspace:str,request:Request):
        http.query(request,[]);p=await http.body(request,'generateReport')
        _,value=store.command(http.token(request),workspace,'generateReport',request.headers.get('Idempotency-Key'),p,lambda db,actor:(202,lib.submit(db,actor,workspace,p)),lambda db,actor:lib.prepare(db,actor,workspace,p))
        return http.reply('generateReport',202,workspace,value)
    @app.get('/local/workspaces/{workspace}/reports/sources')
    @app.get('/local/workspaces/{workspace}/reports/plans')
    @app.get('/local/workspaces/{workspace}/reports/history')
    @app.get('/local/workspaces/{workspace}/reports/sources/{identifier}/publications')
    def listing(workspace:str,request:Request,identifier:str|None=None,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'报告分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);lib.sources.boards.guard(db,actor,workspace);path=request.url.path;items=[]
            if path.endswith('/publications'):
                http.contracts.definition('common.schema.json','Id',identifier)
                items=[json.loads(row[0]) for row in db.execute('SELECT ref FROM report_publications WHERE workspace=? AND source=? ORDER BY sequence DESC',(workspace,identifier))]
            elif path.endswith('/sources'):items=[json.loads(row[0]) for row in db.execute('SELECT ref FROM report_source_heads WHERE workspace=? ORDER BY id',(workspace,))]
            elif path.endswith('/plans'):
                items=[json.loads(row[0]) for row in db.execute('SELECT body FROM report_plans WHERE workspace=? ORDER BY id',(workspace,))]
            else:items=[json.loads(row[0])['version'] for row in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='report' ORDER BY created DESC,id DESC",(workspace,))]
            page=store.page(db,actor,workspace,encode(dict(resource=path,limit=limit)),items,dict(id=workspace,revision=1,sha256=digest(items)),limit,cursor);out=[]
            for item in page['items']:
                if path.endswith('/publications'):out.append(lib.sources.publication(db,actor,workspace,item)[0])
                elif path.endswith('/sources'):out.append(lib.sources.source(db,actor,workspace,item))
                elif path.endswith('/plans'):
                    # Historical paused plans remain readable; actual execution rechecks current controls.
                    for ref in item['payload']['evidence_versions']:lib.sources.source(db,actor,workspace,ref)
                    out.append(item)
                else:out.append(lib.read(db,actor,workspace,item['id']))
            page['items']=out;return http.envelope(workspace,page)
    @app.get('/local/workspaces/{workspace}/reports/versions/{identifier}')
    def report(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:return http.envelope(workspace,lib.read(db,http.access(db,request,workspace),workspace,identifier))
    return lib
