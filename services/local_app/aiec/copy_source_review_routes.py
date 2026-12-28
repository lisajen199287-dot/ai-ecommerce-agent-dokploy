"""Local operator review of source-bound copy sentences, separate from dictionary checks."""
from fastapi import Request
from .copy_source_review import CopySourceReviews
from .store import Failure


def register_copy_source_review_routes(app,copies,http):
    store,contracts=http.store,http.contracts;lib=CopySourceReviews(copies);lib.initialize();app.state.copy_source_reviews=lib

    @app.get('/local/workspaces/{workspace}/copy/source-reviews/context/{identifier}')
    @app.get('/local/workspaces/{workspace}/copy/source-reviews/draft/{identifier}')
    @app.get('/local/workspaces/{workspace}/copy/source-reviews/{identifier}')
    def read(workspace:str,identifier:str,request:Request):
        http.query(request,[]);contracts.definition('common.schema.json','Id',identifier)
        with store.connection() as db:
            db.execute('BEGIN');http.access(db,request,workspace)
            value=lib.context(db,workspace,identifier) if '/context/' in request.url.path else lib.draft(db,workspace,identifier) if '/draft/' in request.url.path else lib.read(db,workspace,identifier)
            return http.envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/copy/source-reviews/history/{identifier}')
    def history(workspace:str,identifier:str,request:Request,limit:int=10,cursor:str|None=None):
        http.query(request,['limit','cursor']);contracts.definition('common.schema.json','Id',identifier)
        if not 1<=limit<=50 or cursor is not None and len(cursor)>2000:raise Failure(422,'来源审核分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);return http.envelope(workspace,lib.history(db,actor,workspace,identifier,limit,cursor))

    @app.post('/local/workspaces/{workspace}/copy/source-reviews')
    async def create(workspace:str,request:Request):
        http.query(request,[])
        if len(await request.body())>1024*1024:raise Failure(413,'来源审核请求超过1MiB，未保存部分记录。')
        payload=await http.json_body(request);contracts.definition('local-copy-source-review.schema.json','Create',payload);key=request.headers.get('Idempotency-Key')
        status,value=store.command(http.token(request),workspace,'reviewCopySources',key,payload,lambda db,actor:(200,lib.create(db,actor,workspace,payload)),lambda db,actor:lib.precheck(db,actor,workspace,payload,key))
        return http.envelope(workspace,value)
    return lib
