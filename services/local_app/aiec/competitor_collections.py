"""Explicitly activated, fenced collection plans and immutable public-page observations."""
from datetime import datetime, timezone
import json
from urllib.parse import urlsplit
from .competitor_monitors import CompetitorMonitors
from .product_pages import PageReader, product_node, url_parts
from .profile_schedule import next_slot, latest_due, skipped_slots
from .service import Service
from .store import Failure, digest, encode, now, problem

METHOD='schema-product-observation-v1'


def extract_metrics(raw, metrics):
    pointer, product=product_node(raw)
    def text(value, maximum=12000):
        if not isinstance(value,str) or not value.strip() or len(value)>maximum or '\0' in value:raise Failure(422,'结构化竞品字段不是完整有效文本。')
        return value
    name=text(product['name'],500) if 'name' in product else None
    values=[]
    for metric in metrics:
        value=None;reason='页面未明确提供该指标及必要口径。';path=None
        if metric=='price' and 'offers' in product:
            offers=product['offers'];offers=offers if isinstance(offers,list) else [offers]
            if len(offers)>100:raise Failure(413,'页面报价超过100条，未截断。')
            value=[];path=pointer+'/offers'
            for offer in offers:
                if not isinstance(offer,dict):raise Failure(422,'页面报价结构无效。')
                # Preserve declarations without choosing a variant, converting currency or inferring sales.
                row={k:text(offer[k],2000) for k in ['@type','price','priceCurrency','lowPrice','highPrice','offerCount','availability','sku','url','priceValidUntil'] if k in offer}
                if not any(k in row for k in ['price','lowPrice','highPrice']) or 'priceCurrency' not in row:
                    value=None;break
                value.append(row)
        if metric=='reviews' and 'review' in product:
            reviews=product['review'];reviews=reviews if isinstance(reviews,list) else [reviews]
            if len(reviews)>100:raise Failure(413,'页面评论超过100条，未截断。')
            value=[];path=pointer+'/review'
            for review in reviews:
                if not isinstance(review,dict) or 'reviewBody' not in review:raise Failure(422,'页面评论缺少明确原文。')
                row=dict(body=text(review['reviewBody']),published_at=text(review['datePublished'],100) if 'datePublished' in review else None)
                if 'reviewRating' in review:
                    rating=review['reviewRating']
                    if not isinstance(rating,dict):raise Failure(422,'页面评论评分结构无效。')
                    row['rating']={k:text(rating[k],100) for k in ['ratingValue','bestRating','worstRating'] if k in rating}
                value.append(row)
        values.append(dict(metric=metric,state='observed' if value else 'unknown',value=value if value else None,
            source_pointer=path if value else None,reason=None if value else reason,statistical_window=None))
    return dict(method=METHOD,title=name,metrics=values,scope='Only declarations embedded in one Product;no external links or scripts followed')


class CompetitorCollections:
    def __init__(self,store,contracts,reader=None,clock=None):
        self.store,self.contracts=store,contracts;self.monitors=CompetitorMonitors(store,contracts)
        self.service=Service(store,contracts);self.reader=reader or PageReader();self.clock=clock or (lambda:datetime.now(timezone.utc))

    def initialize(self):
        self.monitors.initialize()
        with self.store.connection() as db:
            db.executescript('CREATE TABLE IF NOT EXISTS competitor_collection_plans(workspace TEXT,id TEXT,body TEXT NOT NULL,PRIMARY KEY(workspace,id));CREATE TABLE IF NOT EXISTS competitor_collection_runs(job TEXT PRIMARY KEY,workspace TEXT NOT NULL,policy TEXT NOT NULL,slot TEXT,attempt INTEGER NOT NULL);CREATE TABLE IF NOT EXISTS competitor_collection_artifacts(workspace TEXT,artifact TEXT,policy TEXT NOT NULL,PRIMARY KEY(workspace,artifact));')

    def plan(self,db,w,identifier):
        row=db.execute('SELECT body FROM competitor_collection_plans WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        return json.loads(row[0]) if row else None

    def save_plan(self,db,w,identifier,value):
        db.execute('INSERT OR REPLACE INTO competitor_collection_plans VALUES(?,?,?)',(w,identifier,encode(value)))

    def policy(self,db,actor,w,ref):
        self.monitors.access.guard(db,actor,w,'policy.read')
        value,_=self.store.object(db,w,ref['id'],'competitor_collection_policy',ref)
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'采集来源绑定已撤回。','policy_unconfirmed')
        if digest({k:v for k,v in value.items() if k!='version'})!=ref['sha256']:raise Failure(409,'采集来源绑定摘要不同。','version_conflict')
        self.monitors.read(db,actor,w,value['configuration_version'])
        return value

    def activate(self,db,actor,w,identifier,payload):
        self.monitors.access.guard(db,actor,w,'policy.execute');self.monitors.current(db,actor,w,identifier)
        allowed={'configuration_version','expected_version','source_url','confirmed_public_or_fictional','active'}
        if not isinstance(payload,dict) or set(payload)!=allowed or type(payload['active']) is not bool or type(payload['confirmed_public_or_fictional']) is not bool:raise Failure(422,'采集绑定需要完整版本、明确来源与启停决定。')
        for key in ['configuration_version','expected_version']:
            if payload[key] is not None:self.contracts.definition('common.schema.json','VersionRef',payload[key])
        current=self.monitors.current(db,actor,w,identifier)['configuration']
        if current['version']!=payload['configuration_version']:raise Failure(409,'监控配置已变化，请重新核对来源绑定。','version_conflict')
        old=self.plan(db,w,identifier)
        if (old['policy_version'] if old else None)!=payload['expected_version']:raise Failure(409,'采集控制已变化，请刷新。','version_conflict')
        if not old and db.execute('SELECT count(*) FROM competitor_collection_plans WHERE workspace=?',(w,)).fetchone()[0]>=200:raise Failure(413,'采集计划最多200份。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='competitor_collection_policy'",(w,)).fetchone()[0]>=2000:raise Failure(413,'采集来源绑定版本最多2000份，未删除历史。')
        url_parts(payload['source_url'])
        if current['target_url'] and current['target_url']!=payload['source_url']:raise Failure(422,'采集链接必须与固定监控目标完全相同。')
        if payload['active'] and (not payload['confirmed_public_or_fictional'] or not current['enabled']):raise Failure(403,'需启用配置并确认本机允许保存该公开或虚构来源。','policy_unconfirmed')
        if old and old['active_job']:
            _,job=self.store.job(db,w,old['active_job'])
            if job['state'] in ['queued','running']:
                job.update(state='cancelled',cancel_requested=True,finished_at=now(),revision=job['revision']+1)
                db.execute('UPDATE jobs SET body=?,epoch=epoch+1,lease=0 WHERE id=?',(encode(job),job['id']))
        authority=self.monitors.access.authority(db,w)
        policy=self.store.put(db,w,'competitor_collection_policy',dict(configuration_version=current['version'],monitor_id=identifier,source_url=payload['source_url'],external_store=current['external_store'],confirmed_public_or_fictional=payload['confirmed_public_or_fictional'],evaluation_only=True,usage_policy_ref=authority,method=METHOD,created_at=now(),created_by=actor),revision=old['policy_version']['revision']+1 if old else 1)
        due=next_slot(self.clock(),current['schedule']).isoformat() if payload['active'] and current['schedule']['frequency']!='manual' else None
        plan=dict(policy_version=policy['version'],source_url=payload['source_url'],active=payload['active'],actor=actor,next_due_at=due,active_job=None,last_job=None,last_error=None,last_checked_at=self.clock().isoformat())
        self.save_plan(db,w,identifier,plan);self.store.audit(db,actor,w,'competitor.collection.activate' if payload['active'] else 'competitor.collection.pause',policy['version']['id'])
        return plan

    def prepare(self,db,actor,w,payload):
        self.contracts.input('collectCompetitorData',payload);self.monitors.access.guard(db,actor,w,'policy.execute')
        policy=self.policy(db,actor,w,payload['source_policy_version']);current=self.monitors.current(db,actor,w,policy['monitor_id'])['configuration']
        plan=self.plan(db,w,policy['monitor_id'])
        if (not plan or not plan['active'] or plan['policy_version']!=policy['version'] or not current['enabled'] or current['version']!=payload['configuration_version'] or current['version']!=policy['configuration_version']):raise Failure(409,'采集配置或来源控制已停用/更新，任务未自动迁移。','version_conflict')
        return dict(policy=policy,configuration=current,refs=[current['version'],policy['version']])

    def submit(self,db,actor,w,payload,slot=None,attempt=1,retry_of=None):
        context=self.prepare(db,actor,w,payload);identifier=context['policy']['monitor_id'];plan=self.plan(db,w,identifier)
        if plan['active_job']:
            _,old=self.store.job(db,w,plan['active_job'])
            if old['state'] in ['queued','running']:raise Failure(409,'此来源已有采集任务，未重复提交。','version_conflict')
        job=self.store.new_job(db,actor,w,'collectCompetitorData',payload,context['refs'],retry_of)
        db.execute('INSERT INTO competitor_collection_runs VALUES(?,?,?,?,?)',(job['id'],w,payload['source_policy_version']['id'],slot,attempt))
        plan.update(active_job=job['id'],last_job=job['id'],last_error=None);self.save_plan(db,w,identifier,plan)
        return job

    def retry(self,db,actor,w,job,payload):
        record=db.execute('SELECT * FROM competitor_collection_runs WHERE job=?',(job['id'],)).fetchone()
        policy=self.policy(db,actor,w,payload['source_policy_version']);plan=self.plan(db,w,policy['monitor_id'])
        if not record or not plan or plan['last_job']!=job['id']:raise Failure(409,'已有更新采集，不能重试旧任务。','version_conflict')
        return self.submit(db,actor,w,payload,record['slot'],record['attempt']+1,job['id'])

    def tick(self):
        count=0;clock=self.clock().astimezone(timezone.utc)
        with self.store.transaction() as db:
            for row in db.execute('SELECT * FROM competitor_collection_plans ORDER BY workspace,id').fetchall():
                w,identifier=row['workspace'],row['id'];plan=json.loads(row['body'])
                if not plan['active'] or plan['last_error'] or plan['active_job'] or not plan['next_due_at'] or clock<datetime.fromisoformat(plan['last_checked_at']) or clock<datetime.fromisoformat(plan['next_due_at']):continue
                try:
                    self.store.authorize(db,plan['actor'],w);policy=self.policy(db,plan['actor'],w,plan['policy_version']);configuration=self.monitors.current(db,plan['actor'],w,identifier)['configuration']
                    lower=datetime.fromisoformat(plan['next_due_at']);slot=latest_due(clock,configuration['schedule'],lower)
                    if slot is None:continue
                    skipped=skipped_slots(lower,slot,configuration['schedule'])
                    self.submit(db,plan['actor'],w,dict(configuration_version=policy['configuration_version'],source_policy_version=policy['version']),slot.isoformat())
                    self.store.audit(db,plan['actor'],w,'competitor.collection.skipped_slots:'+str(skipped),policy['version']['id']);count+=1
                except Failure as error:
                    plan.update(last_error=problem(error),last_checked_at=clock.isoformat());self.save_plan(db,w,identifier,plan)
        return count

    def calculate(self,context,check):
        captured=self.reader.capture(context['policy']['source_url'],check);check()
        return dict(captured,parsed=extract_metrics(captured['raw'],context['configuration']['metrics']))

    def artifact(self,db,w,content,media_type,refs,origin,policy):
        value=self.service.artifact(db,w,content,media_type,refs,origin)
        db.execute('INSERT INTO competitor_collection_artifacts VALUES(?,?,?)',(w,value['version']['id'],policy['id']));return value

    def publish(self,db,actor,w,payload,captured,job_id):
        context=self.prepare(db,actor,w,payload);refs=context['refs'];policy=context['policy'];origin=captured['origin']
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='competitor_snapshot'",(w,)).fetchone()[0]>=2000:raise Failure(413,'竞品快照已达2000份，未删除历史。')
        raw=self.artifact(db,w,captured['raw'],'application/octet-stream',refs,origin,policy['version'])
        observation=dict(evidence_type='web_observation',external=dict(platform='http',account_id=urlsplit(policy['source_url']).hostname,resource_type='competitor_page',external_id=policy['source_url'] if len(policy['source_url'])<=512 else 'url-sha256:'+digest(policy['source_url'])),observed_at=captured['receipt']['observed_at'],retention='approved_persistent',policy_ref=policy['version'])
        db.execute('INSERT INTO source_observations VALUES(?,?)',(raw['version']['id'],encode(observation)))
        gaps=[dict(metric=m['metric'],reason=m['reason']) for m in captured['parsed']['metrics'] if m['state']=='unknown']
        errors=self.artifact(db,w,encode(dict(job_id=job_id,unknown_metrics=gaps,errors=[])).encode(),'application/json',refs+[raw['version']],origin,policy['version'])
        provenance=self.service.provenance(db,w,refs+[raw['version']],policy['version']);provenance['gaps'].append('公开网页声明未经业务核实；未提供指标为unknown，未推算成交/流量/排名。')
        value=self.store.put(db,w,'competitor_snapshot',dict(configuration_version=payload['configuration_version'],source_policy_version=policy['version'],job_id=job_id,source_url=policy['source_url'],receipt=captured['receipt'],raw_artifact=raw,errors_artifact=errors,observation=captured['parsed'],provenance=provenance,created_at=now(),evaluation_only=True),origin=origin)
        result=dict(requirement_id='REQ-027',operation_id='collectCompetitorData',data=dict(snapshot=value['version'],collected=1,failed=0,errors_artifact=errors,provenance=provenance))
        self.contracts.definition('intelligence.schemas.json','collectCompetitorDataResult',result)
        return result,value['version']

    def finished(self,db,job,state):
        row=db.execute('SELECT * FROM competitor_collection_runs WHERE job=?',(job['id'],)).fetchone()
        if not row:return
        policy,_=self.store.object(db,job['workspace_id'],row['policy'],'competitor_collection_policy');w=job['workspace_id'];plan=self.plan(db,w,policy['monitor_id'])
        if not plan or plan['policy_version']!=policy['version'] or plan['active_job']!=job['id']:return
        plan.update(active_job=None,last_checked_at=self.clock().isoformat(),last_error=None if state=='succeeded' else dict(state=state,job_id=job['id'],problems=job['problems']))
        if row['slot'] and state=='succeeded':
            config,_=self.store.object(db,w,policy['configuration_version']['id'],'competitor_monitor',policy['configuration_version']);plan['next_due_at']=next_slot(datetime.fromisoformat(row['slot']),config['schedule']).isoformat()
        self.save_plan(db,w,policy['monitor_id'],plan)

    def read(self,db,actor,w,identifier):
        value,_=self.store.object(db,w,identifier,'competitor_snapshot');self.policy(db,actor,w,value['source_policy_version'])
        if digest({k:v for k,v in value.items() if k!='version'})!=value['version']['sha256']:raise Failure(409,'竞品快照摘要不同。','version_conflict')
        for ref in [value['version'],value['raw_artifact']['version'],value['errors_artifact']['version']]:
            if self.store.origin(db,w,ref['id']) not in ['fictional','unverified_upload']:raise Failure(403,'竞品快照来源已撤回。','policy_unconfirmed')
        return value

    def artifact_access(self,db,actor,w,value):
        row=db.execute('SELECT policy FROM competitor_collection_artifacts WHERE workspace=? AND artifact=?',(w,value['version']['id'])).fetchone()
        if not row:return
        ref=self.store.object(db,w,row['policy'],'competitor_collection_policy')[0]['version'];self.policy(db,actor,w,ref)
        if self.store.origin(db,w,value['version']['id']) not in ['fictional','unverified_upload']:raise Failure(403,'竞品附件来源已撤回。','policy_unconfirmed')
        for source in value.get('source_versions',[]):
            parent,_=self.store.object(db,w,source['id'],version=source)
            if self.store.origin(db,w,source['id']) not in ['first_party','fictional','unverified_upload']:raise Failure(403,'竞品附件上游来源已撤回。','policy_unconfirmed')
        _,raw=self.store.object(db,w,value['version']['id'],'artifact',value['version'])
        if raw is None or digest(raw)!=value['version']['sha256'] or len(raw)!=value['byte_length']:raise Failure(409,'竞品附件字节不同。','version_conflict')
