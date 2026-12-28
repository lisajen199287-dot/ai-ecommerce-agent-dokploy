"""Native alert rule configuration and local monitoring/evidence reads."""
import json
from fastapi import Request
from .alert_rules import AlertRules,CATEGORIES,ENGINE
from .store import Failure,encode,digest

def register_alert_routes(app,http):
    lib=AlertRules(http.store,http.contracts);lib.initialize();store=http.store
    @app.put('/v1/workspaces/{workspace}/alert-rules/{identifier}/versions')
    async def save(workspace:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.body(request,'saveAlertRule')
        def cached(db,actor):
            lib.guard(db,actor,workspace,True);lib.policy(db,actor,workspace,p['dedup_policy_version'],p['enabled'])
            row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,'saveAlertRule:'+identifier,request.headers.get('Idempotency-Key'))).fetchone()
            if row:lib.read_rule(db,actor,workspace,json.loads(row[0])['data']['rule_version'])
        _,v=store.command(http.token(request),workspace,'saveAlertRule:'+identifier,request.headers.get('Idempotency-Key'),p,lambda db,actor:(200,lib.save(db,actor,workspace,identifier,p)),cached)
        return http.reply('saveAlertRule',200,workspace,v)
    @app.get('/local/workspaces/{workspace}/alerts/setup')
    def setup(workspace:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace)
            can=bool(db.execute("SELECT 1 FROM policy_permissions WHERE workspace=? AND actor=? AND capability='policy.execute' AND active=1",(workspace,actor)).fetchone())
            return http.envelope(workspace,dict(engine=ENGINE,categories=CATEGORIES,can_write=can,notification='in_app_event_ledger',external_delivery=False,maximum_rules=200,maximum_bindings=20))
    @app.get('/local/workspaces/{workspace}/alerts/sources/{identifier}')
    def source(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace)
            row=db.execute('SELECT ref FROM report_source_heads WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
            if not row:raise Failure(404,'监控来源不可访问。','not_found')
            source=lib.sources.source(db,actor,workspace,json.loads(row[0]))
            return http.envelope(workspace,dict(source=source,metric=lib.boards.metric(db,actor,workspace,source['metric_version'])))
    @app.post('/local/workspaces/{workspace}/alerts/policies')
    @app.post('/local/workspaces/{workspace}/alerts/rules/{identifier}/check')
    @app.post('/local/workspaces/{workspace}/alerts/events/{identifier}/read')
    @app.post('/local/workspaces/{workspace}/alerts/events/{identifier}/close')
    async def mutate(workspace:str,request:Request,identifier:str|None=None):
        http.query(request,[]);p=await http.json_body(request);path=request.url.path;operation='localAlert:'+path
        if path.endswith('/check'):
            if not isinstance(p,dict) or set(p)!={'rule_version'}:raise Failure(422,'判断需固定规则版本。')
            http.contracts.definition('common.schema.json','VersionRef',p['rule_version'])

        def action(db,actor):
            lib.guard(db,actor,workspace,True)
            if path.endswith('/policies'):return 200,lib.create_policy(db,actor,workspace,p)
            if path.endswith('/check'):
                if not isinstance(p,dict) or set(p)!={'rule_version'}:raise Failure(422,'判断需固定规则版本。')
                return 200,lib.check(db,actor,workspace,identifier,p['rule_version'])
            return 200,lib.event_action(db,actor,workspace,identifier,p,path.endswith('/close'))
        def check(db,actor):
            lib.guard(db,actor,workspace,True)
            if path.endswith('/check'):
                lib.read_rule(db,actor,workspace,p['rule_version'],True)
                row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,request.headers.get('Idempotency-Key'))).fetchone()
                if row:lib.read_evaluation(db,actor,workspace,json.loads(row[0])['evaluation']['version'])
            elif '/events/' in path:lib.event(db,actor,workspace,identifier)
            else:
                row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,request.headers.get('Idempotency-Key'))).fetchone()
                if row:lib.policy(db,actor,workspace,json.loads(row[0])['version'])
        _,v=store.command(http.token(request),workspace,operation,request.headers.get('Idempotency-Key'),p,action,check)
        return http.envelope(workspace,v)
    @app.get('/local/workspaces/{workspace}/alerts/rules/{identifier}')
    @app.get('/local/workspaces/{workspace}/alerts/events/{identifier}')
    def read(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace)
            return http.envelope(workspace,lib.event(db,actor,workspace,identifier) if '/events/' in request.url.path else lib.current(db,actor,workspace,identifier))
    @app.get('/local/workspaces/{workspace}/alerts/rules')
    @app.get('/local/workspaces/{workspace}/alerts/events')
    @app.get('/local/workspaces/{workspace}/alerts/evaluations')
    @app.get('/local/workspaces/{workspace}/alerts/rules/{identifier}/versions')
    def listing(workspace:str,request:Request,identifier:str|None=None,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor and len(cursor)>2000:raise Failure(422,'预警分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace);path=request.url.path
            if path.endswith('/versions'):
                http.contracts.definition('common.schema.json','Id',identifier)
                items=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='alert_rule' AND json_extract(body,'$.rule_id')=? ORDER BY created DESC,id DESC",(workspace,identifier))]
            elif path.endswith('/rules'):items=[r[0] for r in db.execute('SELECT id FROM alert_rule_heads WHERE workspace=? ORDER BY id',(workspace,))]
            elif path.endswith('/events'):items=[r[0] for r in db.execute('SELECT id FROM alert_events WHERE workspace=? ORDER BY rowid DESC',(workspace,))]
            else:items=[json.loads(r[0]) for r in db.execute('SELECT ref FROM alert_evaluations WHERE workspace=? ORDER BY sequence DESC',(workspace,))]
            page=store.page(db,actor,workspace,encode(dict(resource=path,limit=limit)),items,dict(id=workspace,revision=1,sha256=digest(items)),limit,cursor)
            page['items']=[lib.read_rule(db,actor,workspace,x) if path.endswith('/versions') else lib.current(db,actor,workspace,x) if path.endswith('/rules') else lib.event(db,actor,workspace,x) if path.endswith('/events') else lib.read_evaluation(db,actor,workspace,x) for x in page['items']]
            return http.envelope(workspace,page)
    return lib
