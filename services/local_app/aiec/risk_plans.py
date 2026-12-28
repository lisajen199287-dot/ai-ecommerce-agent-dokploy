"""Fenced periodic HTTPS collection followed by the original asynchronous risk job."""
from datetime import datetime
import json,time
from .profile_schedule import next_slot,latest_due,skipped_slots
from .store import Failure,encode,now

class RiskPlans:
    def __init__(self,lib):self.lib=lib;self.store=lib.store
    def get(self,db,w,identifier):
        row=db.execute('SELECT * FROM risk_monitor_plans WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        return (dict(row),json.loads(row['body'])) if row else (None,None)
    def save(self,db,w,identifier,p):
        db.execute('UPDATE risk_monitor_plans SET body=? WHERE workspace=? AND id=?',(encode(p),w,identifier))
    def reset(self,db,actor,w,identifier,monitor):
        row,old=self.get(db,w,identifier)
        if old and old['active_job']:
            _,job=self.store.job(db,w,old['active_job'])
            if job['state'] in ['queued','running']:
                job.update(state='cancelled',cancel_requested=True,finished_at=now(),revision=job['revision']+1)
                db.execute('UPDATE jobs SET body=?,epoch=epoch+1,lease=0 WHERE id=?',(encode(job),job['id']))
        due=next_slot(self.lib.clock(),monitor['schedule']).isoformat() if monitor['enabled'] and monitor['schedule']['frequency']!='manual' else None
        p=dict(monitor_version=monitor['version'],actor=actor,next_due_at=due,active_job=None,last_job=None,last_error=None,last_checked_at=None,skipped_slots=0)
        db.execute('INSERT OR REPLACE INTO risk_monitor_plans(workspace,id,body,epoch) VALUES(?,?,?,?)',(w,identifier,encode(p),(row['epoch']+1) if row else 1))
    def owned(self,db,w,identifier,ref,owner,epoch):
        row,p=self.get(db,w,identifier)
        if not row or row['owner']!=owner or row['epoch']!=epoch or row['lease']<=time.time() or p['monitor_version']!=ref:raise Failure(409,'资讯采集租约或监控已改变，未发布旧捕获。','version_conflict')
        self.lib.monitor(db,p['actor'],w,ref,True)
        return p
    def tick(self,owner,lease_seconds):
        with self.store.connection() as db:rows=[dict(r) for r in db.execute('SELECT * FROM risk_monitor_plans ORDER BY workspace,id')]
        for entry in rows:
            w,identifier=entry['workspace'],entry['id']
            with self.store.transaction() as db:
                row,p=self.get(db,w,identifier)
                if not p or not p['next_due_at'] or p['active_job'] or p['last_error'] or row['lease']>time.time():continue
                slot=datetime.fromisoformat(p['next_due_at'])
                if slot>self.lib.clock():continue
                try:
                    m=self.lib.monitor(db,p['actor'],w,p['monitor_version'],True)
                    if self.lib.guard(db,p['actor'],w,'policy.execute')!=m['authority']:raise Failure(409,'监控操作者权限修订已变化。','version_conflict')
                    latest=latest_due(self.lib.clock(),m['schedule'],slot)
                    if latest is None:continue
                    p['skipped_slots']+=skipped_slots(slot,latest,m['schedule']);p['next_due_at']=latest.isoformat()
                    epoch=row['epoch']+1;self.save(db,w,identifier,p)
                    db.execute('UPDATE risk_monitor_plans SET owner=?,epoch=?,lease=? WHERE workspace=? AND id=?',(owner,epoch,time.time()+max(30,lease_seconds),w,identifier))
                except Failure as error:
                    p['last_error']=dict(status=error.status,detail=error.detail);self.save(db,w,identifier,p);return True
            try:
                # Capture is outside the SQLite write transaction. Revalidate the lease
                # on every network chunk; no content is published after pause/CAS changes.
                with self.store.connection() as db:source=self.lib.capture_context(db,p['actor'],w,m['source_version'])
                def check():
                    with self.store.connection() as db:
                        self.owned(db,w,identifier,m['version'],owner,epoch);self.lib.capture_context(db,p['actor'],w,m['source_version'])
                captured=self.lib.reader.read(source['url'],check);check()
                with self.store.transaction() as db:
                    p=self.owned(db,w,identifier,m['version'],owner,epoch)
                    snapshot=self.lib.publish_news(db,p['actor'],w,m['source_version'],captured)
                    payload=dict(news_snapshot=snapshot['version'],monitor_version=m['version'],rule_version=m['rule_version'],window=snapshot['parsed']['window'])
                    context=self.lib.prepare(db,p['actor'],w,payload);job=self.store.new_job(db,p['actor'],w,'detectSupplyChainRisks',payload,context['refs'])
                    db.execute('INSERT INTO risk_monitor_runs VALUES(?,?,?,?)',(job['id'],w,identifier,p['next_due_at']))
                    p.update(active_job=job['id'],last_job=job['id'],last_checked_at=self.lib.clock().isoformat(),last_error=None);self.save(db,w,identifier,p);db.execute('UPDATE risk_monitor_plans SET lease=0 WHERE workspace=? AND id=?',(w,identifier))
            except Failure as error:
                with self.store.transaction() as db:
                    row,current=self.get(db,w,identifier)
                    if row and row['owner']==owner and row['epoch']==epoch and current['monitor_version']==m['version']:
                        current.update(last_error=dict(status=error.status,detail=error.detail),last_checked_at=self.lib.clock().isoformat());self.save(db,w,identifier,current);db.execute('UPDATE risk_monitor_plans SET lease=0 WHERE workspace=? AND id=?',(w,identifier))
            return True
        return False
    def finished(self,db,job,state):
        row=db.execute('SELECT * FROM risk_monitor_runs WHERE job=?',(job['id'],)).fetchone()
        if not row:return
        _,p=self.get(db,job['workspace_id'],row['monitor'])
        if not p or p['active_job']!=job['id']:return
        m=self.lib.obj(db,job['workspace_id'],p['monitor_version'],'risk_monitor')
        p.update(active_job=None,last_error=None if state=='succeeded' else dict(status=409,detail='原检测任务'+state+'，请核对后重试固定任务。'))
        if state=='succeeded':p['next_due_at']=next_slot(datetime.fromisoformat(row['slot']),m['schedule']).isoformat()
        self.save(db,job['workspace_id'],row['monitor'],p)
    def retry(self,db,actor,w,old,payload):
        context=self.lib.prepare(db,actor,w,payload)
        if context['refs']!=old['input_versions']:raise Failure(409,'原风险输入已改变，未自动迁移重试。','version_conflict')
        row=db.execute('SELECT * FROM risk_monitor_runs WHERE job=?',(old['id'],)).fetchone()
        if row:
            _,plan=self.get(db,w,row['monitor'])
            if not plan or plan['last_job']!=old['id'] or plan['active_job'] or plan['monitor_version']!=payload['monitor_version']:raise Failure(409,'原监控已有其他运行或已改版。','version_conflict')
        job=self.store.new_job(db,actor,w,'detectSupplyChainRisks',payload,context['refs'],old['id'])
        if row:
            db.execute('INSERT INTO risk_monitor_runs VALUES(?,?,?,?)',(job['id'],w,row['monitor'],row['slot']));plan.update(active_job=job['id'],last_job=job['id'],last_error=None);self.save(db,w,row['monitor'],plan)
        return job
    def resume(self,db,actor,w,identifier,p):
        self.lib.guard(db,actor,w,'policy.execute');row,plan=self.get(db,w,identifier)
        if not plan:raise Failure(404,'风险计划不可访问。','not_found')
        if not isinstance(p,dict) or set(p)!={'monitor_version'} or p['monitor_version']!=plan['monitor_version']:raise Failure(409,'需固定当前监控版本。','version_conflict')
        self.lib.monitor(db,actor,w,p['monitor_version'],True)
        if plan['active_job'] or row['lease']>time.time():raise Failure(409,'监控正在采集或执行，请读取原运行。','version_conflict')
        if plan['last_job']:
            _,job=self.store.job(db,w,plan['last_job'])
            if job['state'] in ['failed','cancelled']:raise Failure(409,'先核对并重试原固定检测任务；未重新采集替换依据。','version_conflict')
        plan['last_error']=None;self.save(db,w,identifier,plan);return plan
