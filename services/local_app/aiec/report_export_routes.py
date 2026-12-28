"""Original asynchronous two-format export and current renderer/history views."""
import json
from fastapi import Request
from .report_exports import ReportExports
from .store import Failure,digest,encode

def register_report_export_routes(app,http,font_assets_dir=None):
    lib=ReportExports(http.store,http.contracts,font_assets_dir);lib.initialize();store=http.store
    @app.get('/local/workspaces/{workspace}/report-exports/renderer')
    def renderer(workspace:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,workspace);profile=lib.profile(db,actor,workspace)
            try:lib.runtime();enabled=True;reason=None
            except Failure as error:enabled=False;reason=error.detail
            return http.envelope(workspace,dict(profile=profile,enabled=enabled,reason=reason))
    @app.post('/v1/workspaces/{workspace}/report-exports')
    async def export(workspace:str,request:Request):
        http.query(request,[]);p=await http.body(request,'exportReport');key=request.headers.get('Idempotency-Key')
        _,value=store.command(http.token(request),workspace,'exportReport',key,p,
            lambda db,actor:(202,store.new_job(db,actor,workspace,'exportReport',p,lib.prepare(db,actor,workspace,p)['refs'])),
            lambda db,actor:lib.prepare(db,actor,workspace,p))
        return http.reply('exportReport',202,workspace,value)
    @app.get('/local/workspaces/{workspace}/report-exports')
    def listing(workspace:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'导出分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);lib.reports.sources.boards.guard(db,actor,workspace)
            refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='report_export' ORDER BY created DESC,id DESC",(workspace,))]
            page=store.page(db,actor,workspace,encode(dict(resource='report-exports',limit=limit)),refs,dict(id=workspace,revision=1,sha256=digest(refs)),limit,cursor)
            page['items']=[lib.read(db,actor,workspace,r['id']) for r in page['items']];return http.envelope(workspace,page)
    return lib
