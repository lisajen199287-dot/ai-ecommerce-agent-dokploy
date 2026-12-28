"""Source-bound local package controls and the original asynchronous package API."""
import json
from fastapi import Request
from .packages import Packages
from .store import Failure


def register_package_routes(app,store,contracts,http):
    packages=Packages(store,contracts);packages.initialize()
    app.state.packages=packages

    @app.get('/local/workspaces/{workspace}/audience-packages/saved')
    def saved(workspace:str, request:Request):
        """Only summaries for current rules. Reading identifiers still requires a fresh permit."""
        http.query(request,set())
        with store.connection() as db:
            db.execute('BEGIN')
            actor=http.access(db,request,workspace)
            packages.access.guard(db,actor,workspace,'policy.read')
            # Scan each source once, even at the per-workspace limit of 50 audiences.
            # Do not load package members, uploaded files or individual decisions for the list.
            previews={}
            for rule_id,count in db.execute("""SELECT json_extract(body,'$.snapshot.input_versions[1].id'),
                    json_extract(body,'$.snapshot.accepted_count.value') FROM objects
                    WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.snapshot.kind')='audience'
                    ORDER BY created DESC,id DESC""",(workspace,)):
                previews.setdefault(rule_id,count)
            outputs={}
            for rule_id,identifier,fmt in db.execute("""SELECT json_extract(body,'$.audience_version.id'),id,
                    json_extract(body,'$.format') FROM objects WHERE workspace=? AND kind='audience_package'
                    ORDER BY created DESC,id DESC""",(workspace,)):
                outputs.setdefault(rule_id,{}).setdefault(fmt,identifier)
            items=[]
            for row in db.execute('SELECT body FROM audiences WHERE workspace=?',(workspace,)):
                ref=json.loads(row[0])['version']
                rule=packages.audiences.definition(db,workspace,ref)
                profile=db.execute("""SELECT json_extract(body,'$.snapshot.name') FROM objects
                    WHERE workspace=? AND id=? AND kind='dataset'""",(workspace,rule['profile_version']['id'])).fetchone()
                items.append(dict(name=rule['name'],version=ref,created_at=rule['created_at'],
                    profile_id=rule['profile_version']['id'],profile_name=profile[0] if profile else '历史画像',
                    matched=previews.get(ref['id']),outputs=outputs.get(ref['id'],{})))
            items.sort(key=lambda item:item['created_at'],reverse=True)
            return http.envelope(workspace,dict(items=items))

    @app.get('/local/workspaces/{workspace}/audience-packages/source-context')
    def source_context(workspace:str,profile:str,request:Request):
        http.query(request,{'profile'});contracts.definition('common.schema.json','Id',profile)
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,workspace)
            return http.envelope(workspace,packages.source_context(db,actor,workspace,profile))

    @app.get('/local/workspaces/{workspace}/audience-packages/setup')
    def setup(workspace:str,profile:str,request:Request):
        http.query(request,{'profile'})
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,workspace)
            return http.envelope(workspace,packages.setup(db,actor,workspace,profile))

    @app.post('/v1/workspaces/{workspace}/audience-package-permissions')
    async def permission(workspace:str,request:Request):
        payload=await http.json_body(request)
        contracts.definition('local-packages.schema.json','PermissionInput',payload)
        key=request.headers.get('Idempotency-Key');operation='localPackagePermission'
        def precheck(db,actor):
            packages.access.guard(db,actor,workspace,'policy.execute')
            _,basis=packages.qualify(db,workspace,payload['profile_version'],actor)
            head=packages.head(db,workspace,payload['profile_version']['id'])
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            expected=json.loads(cached[0])['permission_version'] if cached else payload['expected_version']
            if basis['version']!=payload['basis_version'] or (head['version'] if head else None)!=expected:
                raise Failure(409,'逐项许可已更新，旧提交没有覆盖当前版本。','version_conflict')
            if cached:packages.permit(db,actor,workspace,payload['profile_version'])
        status,result=store.command(http.token(request),workspace,operation,key,payload,
            lambda db,actor:(200,packages.permission(db,actor,workspace,payload)),precheck)
        return http.envelope(workspace,result)

    @app.post('/v1/workspaces/{workspace}/audience-packages')
    async def prepare(workspace:str,request:Request):
        operation='prepareAudiencePackage';payload=await http.body(request,operation)
        key=request.headers.get('Idempotency-Key')
        def precheck(db,actor):
            context=packages.prepare(db,actor,workspace,payload)
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            if cached and json.loads(cached[0])['input_versions']!=context['refs']:
                raise Failure(409,'用途依据已改变，旧命令没有绑定到新许可。','version_conflict')
        status,result=store.command(http.token(request),workspace,operation,key,payload,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,payload,packages.prepare(db,actor,workspace,payload)['refs'])),precheck)
        return http.reply(operation,status,workspace,result)

    @app.get('/v1/workspaces/{workspace}/audience-packages/{identifier}')
    def read(workspace:str,identifier:str,request:Request):
        if request.query_params:raise Failure(422,'包读取不接受额外查询参数。')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,workspace)
            return http.envelope(workspace,packages.read(db,actor,workspace,identifier))

    return packages
