"""Frozen native notification proposals and recipient-scoped local inbox controls."""
import json
from fastapi import Request
from .notifications import Notifications
from .store import Failure,digest,encode,now

def register_notification_routes(app,http,receiver_profile=None,risk_reader=None):
    lib=Notifications(http.store,http.contracts,receiver_profile,risk_reader);lib.initialize();store=http.store
    @app.post('/v1/workspaces/{workspace}/notifications:prepare')
    async def prepare(workspace:str,request:Request):
        http.query(request,[]);p=await http.body(request,'prepareNotification');key=request.headers.get('Idempotency-Key')
        def check(db,actor):
            lib.guard(db,actor,workspace,'policy.prepare');row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,'prepareNotification',key)).fetchone()
            if row:
                for proposal in json.loads(row[0])['data']['proposals']:lib.frozen(db,workspace,proposal['version']['id'],actor)
            else:lib.event_context(db,actor,workspace,p)
        _,value=store.command(http.token(request),workspace,'prepareNotification',key,p,lambda db,actor:(200,lib.prepare(db,actor,workspace,p)),check)
        return http.reply('prepareNotification',200,workspace,value)
    @app.get('/local/workspaces/{workspace}/notifications/setup')
    def setup(workspace:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);value=lib.access.setup(db,actor,workspace);descriptor=lib.descriptor()
            return http.envelope(workspace,dict(value,recipient_id=actor,in_app='self_inbox',sms='owned_loopback_interface_test' if descriptor else 'not_connected',receiver=descriptor,external_sms_enabled=False,maximum_event_age_seconds=600))
    @app.post('/local/workspaces/{workspace}/notifications/templates')
    @app.put('/local/workspaces/{workspace}/notifications/subscriptions/{identifier}')
    @app.post('/local/workspaces/{workspace}/notifications/notices/{identifier}/control')
    @app.post('/local/workspaces/{workspace}/notifications/inbox/{identifier}/read')
    async def mutate(workspace:str,request:Request,identifier:str|None=None):
        http.query(request,[]);p=await http.json_body(request);path=request.url.path;operation='localNotification:'+path;key=request.headers.get('Idempotency-Key')
        def action(db,actor):
            if path.endswith('/templates'):return 200,lib.create_template(db,actor,workspace,p)
            if '/subscriptions/' in path:return 200,lib.save_subscription(db,actor,workspace,identifier,p)
            if path.endswith('/control'):return 200,lib.control(db,actor,workspace,identifier,p)
            lib.guard(db,actor,workspace);lib.notice(db,actor,workspace,identifier)
            if p!={}:raise Failure(422,'站内信已读不需要额外字段。')
            row=db.execute('SELECT 1 FROM notification_inbox WHERE workspace=? AND recipient=? AND id=?',(workspace,actor,identifier)).fetchone()
            if not row:raise Failure(404,'站内信不可访问。','not_found')
            db.execute('UPDATE notification_inbox SET read_at=? WHERE workspace=? AND recipient=? AND id=?',(now(),workspace,actor,identifier));return 200,dict(id=identifier,read=True)
        def check(db,actor):
            lib.guard(db,actor,workspace,'policy.prepare' if path.endswith('/templates') else 'policy.read' if path.endswith('/read') else 'policy.execute')
            if '/notices/' in path:lib.notice(db,actor,workspace,identifier)
            row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
            if row:
                reply=json.loads(row[0])
                if path.endswith('/templates'):lib.template(db,actor,workspace,reply['version'])
                elif '/subscriptions/' in path:lib.subscription(db,actor,workspace,reply['version'])
                elif path.endswith('/read'):lib.notice(db,actor,workspace,identifier)
        _,value=store.command(http.token(request),workspace,operation,key,p,action,check);return http.envelope(workspace,value)
    @app.get('/local/workspaces/{workspace}/notifications/notices/{identifier}')
    def notice(workspace:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            actor=http.access(db,request,workspace);_,n=lib.notice(db,actor,workspace,identifier);proposal=db.execute('SELECT id FROM notification_proposals WHERE workspace=? AND notice=?',(workspace,identifier)).fetchone();f=lib.frozen(db,workspace,proposal[0],actor)
            row=db.execute('SELECT body FROM notification_executions WHERE workspace=? AND proposal=?',(workspace,proposal[0])).fetchone();delivery=db.execute('SELECT body FROM notification_deliveries WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
            review=db.execute('SELECT body FROM notification_reviews WHERE workspace=? AND id=?',(workspace,f['row']['latest_review'])).fetchone() if f['row']['latest_review'] else None
            return http.envelope(workspace,dict(notice=n,proposal=f['proposal'],review=json.loads(review[0]) if review else None,execution=json.loads(row[0]) if row else None,delivery=json.loads(delivery[0]) if delivery else None,standing_subscription=f['context']['subscription'],actual_carrier_delivery=False))
    @app.get('/local/workspaces/{workspace}/notifications/templates')
    @app.get('/local/workspaces/{workspace}/notifications/subscriptions')
    @app.get('/local/workspaces/{workspace}/notifications/notices')
    @app.get('/local/workspaces/{workspace}/notifications/inbox')
    def listing(workspace:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor and len(cursor)>2000:raise Failure(422,'通知分页参数无效。')
        with store.transaction() as db:
            actor=http.access(db,request,workspace);lib.guard(db,actor,workspace);path=request.url.path
            if path.endswith('/templates'):items=[json.loads(row[0])['version'] for row in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='notification_template' ORDER BY created DESC,id DESC",(workspace,))]
            elif path.endswith('/subscriptions'):items=[dict(row) for row in db.execute('SELECT * FROM notification_subscriptions WHERE workspace=? AND actor=? ORDER BY id',(workspace,actor))]
            elif path.endswith('/inbox'):items=[dict(row) for row in db.execute('SELECT id,body,read_at FROM notification_inbox WHERE workspace=? AND recipient=? ORDER BY rowid DESC',(workspace,actor))]
            else:items=[row[0] for row in db.execute('SELECT id FROM notification_notices WHERE workspace=? AND actor=? ORDER BY rowid DESC',(workspace,actor))]
            page=store.page(db,actor,workspace,encode(dict(resource=path,limit=limit)),items,dict(id=workspace,revision=1,sha256=digest(items)),limit,cursor);output=[]
            for item in page['items']:
                if path.endswith('/templates'):output.append(lib.template(db,actor,workspace,item))
                elif path.endswith('/subscriptions'):output.append(dict(subscription=lib.subscription(db,actor,workspace,json.loads(item['ref'])),last_error=json.loads(item['last_error']) if item['last_error'] else None,cursor=item['cursor']))
                elif path.endswith('/inbox'):
                    lib.notice(db,actor,workspace,item['id']);body=json.loads(item['body']);fixed=lib.obj(db,workspace,body['version'],'notification_message')
                    if fixed!=body:raise Failure(409,'站内信固定原文不同。','version_conflict')
                    output.append(dict(id=item['id'],message=body,read_at=item['read_at']))
                else:output.append(lib.notice(db,actor,workspace,item)[1])
            page['items']=output;return http.envelope(workspace,page)
    return lib
