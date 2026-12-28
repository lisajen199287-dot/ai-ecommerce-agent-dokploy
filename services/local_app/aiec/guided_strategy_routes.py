"""Guided marketing plans stay local and separate from model jobs and campaign execution."""
import json
from collections import Counter
from fastapi import Request

from .guided_strategy import Report, check, require
from .store import Failure, digest, now

KIND = 'guided_strategy'


def audience(look, db, actor, workspace, payload):
    ref = payload['profile']
    if ref is None:
        return None
    source, _, keys = look.source(db, actor, workspace, ref)
    require(len(keys)==1, '请使用只有一个会员 ID 的画像。')
    snap = source['snapshot']
    tags = {f['id']:f['label'] for f in snap['fields']
            if f['id'].startswith('tag:') and f['type']=='boolean' and f.get('sensitivity')=='ordinary'}
    tag = payload['tag']
    require(not tag or tag in tags, '所选标签不属于这批会员画像。')
    seen, ids = set(), set()
    counts = Counter()
    for record in source['records']:
        cells = {c['field_id']:c['cell'] for c in record['cells'] if c['cell']['state']=='known'}
        who = str(cells.get(keys[0],{}).get('value') or '').strip()
        require(who and who not in seen, '画像中存在空白或重复会员 ID，请重新选择。')
        seen.add(who)
        if not tag or cells.get(tag,{}).get('value') is True:
            ids.add(who)
            counts.update(set(label for key,label in tags.items() if cells.get(key,{}).get('value') is True))
    require(ids, '所选标签下没有会员，请调整人群范围。')
    return dict(ids=ids,counts=sorted(counts.items(),key=lambda item:(-item[1],item[0]))[:6],name=snap['name']+' · '+tags.get(tag,'全部会员'))


def register_guided_strategy(app, http, look):
    root = '/local/workspaces/{workspace}/guided-strategies'
    store = http.store

    def validate(db, actor, w, record):
        if record['owner'] != actor:
            raise Failure(404, '找不到该方案。', 'not_found')
        ref = record['version']
        if digest({k:v for k,v in record.items() if k!='version'}) != ref['sha256']:
            raise Failure(409, '方案内容校验未通过。', 'version_conflict')
        if record['input']['profile']:
            look.source(db, actor, w, record['input']['profile'])

    @app.post(root+':preview')
    async def preview_guided_strategy(workspace: str, request: Request):
        """Calculate the requested report without creating a campaign or storing member rows."""
        http.query(request, [])
        payload = await http.json_body(request)
        with store.connection() as db:
            db.execute('BEGIN')
            actor = http.access(db, request, workspace)
            look.seeds.access.guard(db, actor, workspace, 'policy.prepare')
            check(payload)
            scope = audience(look, db, actor, workspace, payload)
            report = Report(payload, scope).generate()
        return http.envelope(workspace, dict(report=report,created_at=now()))

    @app.post(root)
    async def generate_guided_strategy(workspace: str, request: Request):
        http.query(request, [])
        payload = await http.json_body(request)
        verified = {}
        def guard(db, actor):
            look.seeds.access.guard(db,actor,workspace,'policy.prepare')
            check(payload)
            verified['scope'] = audience(look,db,actor,workspace,payload)
        def create(db, actor):
            report = Report(payload, verified['scope']).generate()
            body = dict(owner=actor, created_at=now(), input=payload, report=report)
            return 200, store.put(db,workspace,KIND,body,origin='unverified_upload')
        _, result = store.command(http.token(request),workspace,'generateGuidedStrategyV3',
            request.headers.get('Idempotency-Key'), payload, create, guard)
        with store.connection() as db:
            db.execute('BEGIN')
            actor = http.access(db,request,workspace)
            look.guard(db,actor,workspace)
            value = store.object(db,workspace,result['version']['id'],KIND,result['version'])[0]
            validate(db,actor,workspace,value)
        return http.envelope(workspace,value)

    @app.get(root)
    def list_guided_strategies(workspace: str, request: Request, before: int=0):
        http.query(request, ['before'])
        require(0<=before<2**63, '请刷新方案列表。')
        with store.connection() as db:
            db.execute('BEGIN')
            actor = http.access(db,request,workspace)
            look.guard(db,actor,workspace)
            rows=db.execute("""SELECT rowid,body FROM objects WHERE workspace=? AND kind=?
                AND json_extract(body,'$.owner')=? AND (?=0 OR rowid<?) ORDER BY rowid DESC LIMIT 31""",
                (workspace,KIND,actor,before,before)).fetchall()
            items=[]
            for row in rows[:30]:
                value=json.loads(row['body'])
                try:
                    validate(db,actor,workspace,value)
                except Failure:
                    continue
                p=value['input']
                items.append(dict(id=value['version']['id'],kind=p['kind'],product=p['product'],market=p['market'],
                                  asOf=p['asOf'],created_at=value['created_at'],example=p['example'],
                                  currency=p['currency'],params=p['params'],scoped=p['profile'] is not None))
            return http.envelope(workspace,dict(items=items,before=rows[29]['rowid'] if len(rows)>30 else 0))

    @app.get(root+'/{identifier}')
    def read_guided_strategy(workspace: str, identifier: str, request: Request):
        http.query(request, [])
        with store.connection() as db:
            db.execute('BEGIN')
            actor = http.access(db,request,workspace)
            look.guard(db,actor,workspace)
            value=store.object(db,workspace,identifier,KIND)[0]
            validate(db,actor,workspace,value)
            return http.envelope(workspace,value)
