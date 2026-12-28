"""Local maintenance and structured retrieval for the tag knowledge library."""
from fastapi import Request
from fastapi.responses import JSONResponse
from .tag_knowledge import TagKnowledge
from .store import Failure


def register_tag_knowledge_routes(app, http):
    store, contracts = http.store, http.contracts
    library = TagKnowledge(store, contracts)
    library.initialize()
    path = '/local/workspaces/{workspace}/tag-knowledge'

    @app.get(path)
    def listing(workspace: str, request: Request, limit: int=20, cursor: str | None=None):
        http.query(request,['limit','cursor'])
        if not 1 <= limit <= 100 or cursor is not None and len(cursor)>2000:
            raise Failure(422,'知识库分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace)
            return http.envelope(workspace,library.listing(db,actor,workspace,limit,cursor))

    @app.get(path+'/versions/{identifier}')
    def version(workspace: str, identifier: str, request: Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,workspace);library.guard(db,actor,workspace)
            value=store.object(db,workspace,identifier,'tag_knowledge')[0]
            return http.envelope(workspace,library.read(db,workspace,value['version']))

    @app.get(path+'/versions/{identifier}/retrieve')
    def retrieve(workspace: str, identifier: str, request: Request, q: str='', limit: int=20, cursor: str | None=None):
        http.query(request,['q','limit','cursor'])
        if len(q)>120 or '\0' in q or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:
            raise Failure(422,'检索词最多120字符，分页为1至100。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);value=store.object(db,workspace,identifier,'tag_knowledge')[0]
            return http.envelope(workspace,library.retrieve(db,actor,workspace,value['version'],q,limit,cursor))

    @app.put(path+'/{identifier}/versions')
    async def save(workspace: str, identifier: str, request: Request):
        http.query(request,[]);payload=await http.json_body(request);contracts.definition('local-tag-knowledge.schema.json','Write',payload)
        def check(db,actor):
            library.guard(db,actor,workspace,True);library.source(db,workspace,payload['snapshot_version'])
        status,value=store.command(http.token(request),workspace,'saveTagKnowledge:'+identifier,request.headers.get('Idempotency-Key'),payload,lambda db,actor:(200,library.write(db,actor,workspace,identifier,payload)),check)
        return JSONResponse(http.envelope(workspace,value),status)

    @app.post(path+'/{identifier}/maintain')
    async def maintain(workspace: str, identifier: str, request: Request):
        http.query(request,[]);payload=await http.json_body(request);contracts.definition('local-tag-knowledge.schema.json','Maintain',payload)
        def check(db,actor):
            library.guard(db,actor,workspace,True);head=library.head(db,workspace,identifier);library.read(db,workspace,head['current_version'])
        status,value=store.command(http.token(request),workspace,'maintainTagKnowledge:'+identifier,request.headers.get('Idempotency-Key'),payload,lambda db,actor:(200,library.maintain(db,actor,workspace,identifier,payload)),check)
        return JSONResponse(http.envelope(workspace,value),status)

    return library
