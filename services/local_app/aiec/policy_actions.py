"""Frozen local rule proposals, current review authority and atomic activation receipts."""
import json
import time
from datetime import datetime,timezone
from .access import PolicyAccess
from .policies import Policies
from .service import Service,require_analytics
from .store import Failure,digest,encode,now,uid

REVIEW_SECONDS=600


class PolicyActions:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.policies=Policies(store,contracts);self.access=PolicyAccess(store)

    def initialize(self):
        with self.store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS policy_control_connections(workspace TEXT PRIMARY KEY,id TEXT NOT NULL UNIQUE);
                CREATE TABLE IF NOT EXISTS activation_proposals(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,
                    policy TEXT NOT NULL,context TEXT NOT NULL,latest_review TEXT,created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS activation_reviews(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,
                    proposal TEXT NOT NULL,body TEXT NOT NULL,context TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS activation_executions(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,
                    proposal TEXT NOT NULL UNIQUE,body TEXT NOT NULL);
            ''')
        with self.store.transaction() as db:
            for w in self.store.context(db)['workspaces']:
                db.execute('INSERT OR IGNORE INTO policy_control_connections VALUES(?,?)',(w['id'],uid()))

    @staticmethod
    def target(workspace,policy):return dict(platform='first_party',account_id=workspace,resource_type='business_policy',external_id=policy)

    def candidate(self,db,workspace,policy,ref):
        read=self.policies.fixed(db,workspace,ref['id'])
        if read['head']['policy_id']!=policy or read['definition']['version']!=ref:raise Failure(409,'候选定义不属于此规则或固定摘要不同。','version_conflict')
        if read['head']['kind'] not in ['field_mapping','standardization','tagging','profile']:raise Failure(422,'此种规则尚无本机试算生产者，不能启用。')
        return read

    def sample(self,db,workspace,ref,candidate,kind):
        row=db.execute("SELECT json_extract(body,'$.version'),json_extract(body,'$.snapshot') FROM objects WHERE workspace=? AND id=? AND kind='dataset'",(workspace,ref['id'])).fetchone()
        if not row or json.loads(row[0])!=ref:raise Failure(409,'试算样例版本已不可核对。','version_conflict')
        snapshot=json.loads(row[1]);rule=snapshot['mapping_version'] if kind=='field_mapping' else snapshot['provenance']['rule_version']
        if rule!=candidate or snapshot['state']=='quarantined' or snapshot['accepted_count']['state']!='known' or snapshot['accepted_count']['value']<1:raise Failure(412,'此候选没有可读取的成功试算记录。','policy_unconfirmed')
        # Recheck every actual input in the same workspace; no record decoding is needed.
        for source in snapshot['input_versions']:
            current=db.execute("SELECT json_extract(body,'$.version') FROM objects WHERE workspace=? AND id=?",(workspace,source['id'])).fetchone()
            if not current or json.loads(current[0])!=source:raise Failure(403,'试算样例的来源已不可核验。','policy_unconfirmed')
        quality=snapshot['quality_artifact']['version']
        quality_row=db.execute("SELECT json_extract(body,'$.version') FROM objects WHERE workspace=? AND id=? AND kind='artifact'",(workspace,quality['id'])).fetchone()
        if not quality_row or json.loads(quality_row[0])!=quality:raise Failure(409,'固定试算的质量版本已不可核对。','version_conflict')
        return dict(version=ref,quality_version=quality,state=snapshot['state'],input_count=snapshot['input_count'],accepted_count=snapshot['accepted_count'],rejected_count=snapshot['rejected_count'])

    def find_sample(self,db,workspace,candidate,kind):
        path='$.snapshot.mapping_version.id' if kind=='field_mapping' else '$.snapshot.provenance.rule_version.id'
        rows=db.execute("SELECT json_extract(o.body,'$.version') FROM objects o JOIN jobs j ON j.workspace=o.workspace AND json_extract(j.body,'$.output_version.id')=o.id WHERE o.workspace=? AND o.kind='dataset' AND json_extract(j.body,'$.state')='succeeded' AND json_extract(o.body,?)=? ORDER BY o.created DESC,o.id DESC",(workspace,path,candidate['id'])).fetchall()
        for row in rows:
            try:return self.sample(db,workspace,json.loads(row[0]),candidate,kind)
            except Failure as error:
                if error.status!=412:raise
        raise Failure(412,'请先用此固定候选完成试算并核对质量，再准备本机启用提案。','policy_unconfirmed')

    def prepare_check(self,db,actor,workspace,policy,payload):
        require_analytics(payload['purpose']);stamp=self.access.guard(db,actor,workspace,'policy.prepare')
        self.candidate(db,workspace,policy,payload['candidate_version']);return stamp

    def prepare(self,db,actor,workspace,policy,payload):
        stamp=self.prepare_check(db,actor,workspace,policy,payload);read=self.candidate(db,workspace,policy,payload['candidate_version']);head=read['head']
        if head['version']!=payload['expected_head_version']:raise Failure(409,'规则控制头已改变，请重新核对启用前后值。','version_conflict')
        if head['active_definition_version']==payload['candidate_version']:raise Failure(409,'此版本已经启用，无需重复执行。','version_conflict')
        reason=payload['reason'].strip()
        if not reason:raise Failure(422,'请填写本机启用原因。')
        sample=self.find_sample(db,workspace,payload['candidate_version'],head['kind'])
        connection=db.execute('SELECT id FROM policy_control_connections WHERE workspace=?',(workspace,)).fetchone()[0];target=self.target(workspace,policy)
        context=self.store.put(db,workspace,'policy_action_context',dict(policy_id=policy,purpose='analytics',mode='local_test_only',reason=reason,proposer=stamp,sample=sample,before_head=head,candidate_version=payload['candidate_version'],connection_id=connection,target=target,created_at=now()))
        action=dict(kind='activate_policy',previous_version=head['active_definition_version'],candidate_version=payload['candidate_version'])
        provenance=Service(self.store,self.contracts).provenance(db,workspace,[payload['candidate_version'],sample['version'],context['version']],payload['candidate_version']);provenance['gaps'].append('仅启用本机测试规则；不授予business数据用途或真实渠道权限。')
        proposal=self.store.put(db,workspace,'action_proposal',dict(workspace_id=workspace,connection_id=connection,kind='activate_policy',target=target,before_version=head['version'],payload_sha256=digest(action),input_versions=[payload['candidate_version'],head['version'],sample['version'],context['version']],currency=None,maximum_cost=None,provenance=provenance,payload=action))
        self.contracts.definition('common.schema.json','ActionProposal',proposal)
        db.execute('INSERT INTO activation_proposals VALUES(?,?,?,?,NULL,?)',(proposal['version']['id'],workspace,policy,encode(context['version']),time.time()))
        return proposal

    def frozen(self,db,workspace,identifier):
        row=db.execute('SELECT * FROM activation_proposals WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
        if not row:raise Failure(404,'规则提案不可访问。','not_found')
        proposal,_=self.store.object(db,workspace,identifier,'action_proposal');context,_=self.store.object(db,workspace,json.loads(row['context'])['id'],'policy_action_context',json.loads(row['context']))
        if digest({k:v for k,v in proposal.items() if k!='version'})!=proposal['version']['sha256'] or digest({k:v for k,v in context.items() if k!='version'})!=context['version']['sha256']:raise Failure(409,'固定提案或上下文内容已改变。','version_conflict')
        expected=dict(kind='activate_policy',previous_version=context['before_head']['active_definition_version'],candidate_version=context['candidate_version'])
        connection=db.execute('SELECT id FROM policy_control_connections WHERE workspace=?',(workspace,)).fetchone()
        if not connection or proposal['kind']!='activate_policy' or proposal['workspace_id']!=workspace or proposal['connection_id']!=connection[0] or proposal['target']!=self.target(workspace,row['policy']) or proposal['target']!=context['target'] or proposal['before_version']!=context['before_head']['version'] or proposal['payload']!=expected or proposal['payload_sha256']!=digest(expected) or proposal['currency'] is not None or proposal['maximum_cost'] is not None:raise Failure(409,'提案的目标、控制头或冻结载荷不匹配。','version_conflict')
        read=self.candidate(db,workspace,row['policy'],context['candidate_version']);self.sample(db,workspace,context['sample']['version'],context['candidate_version'],read['head']['kind'])
        return dict(row=row,proposal=proposal,context=context,head=read['head'],candidate=read['definition'])

    def check(self,db,actor,workspace,identifier,payload,capability):
        stamp=self.access.guard(db,actor,workspace,capability);frozen=self.frozen(db,workspace,identifier);proposal=frozen['proposal']
        if payload['proposal_version']!=proposal['version'] or payload['payload_sha256']!=proposal['payload_sha256']:raise Failure(409,'提交引用与冻结提案版本或载荷摘要不同。','version_conflict')
        return stamp,frozen

    def current(self,db,workspace,frozen):
        context=frozen['context'];actual=self.access.guard(db,context['proposer']['actor'],workspace,'policy.prepare')
        if actual!=context['proposer']:raise Failure(409,'提议者访问修订或测试用途依据已改变，请重新准备提案。','version_conflict')
        if frozen['head']['version']!=frozen['proposal']['before_version']:raise Failure(409,'规则控制头已改变，请重新准备提案。','version_conflict')

    def review(self,db,actor,workspace,identifier,payload):
        stamp,frozen=self.check(db,actor,workspace,identifier,payload,'policy.review');self.current(db,workspace,frozen)
        expires=time.time()+REVIEW_SECONDS;value=dict(id=uid(),proposal_version=frozen['proposal']['version'],payload_sha256=frozen['proposal']['payload_sha256'],reviewer_id=actor,expires_at=datetime.fromtimestamp(expires,timezone.utc).isoformat(),decision=payload['decision'])
        self.contracts.definition('common.schema.json','ActionReview',value)
        db.execute('INSERT INTO activation_reviews VALUES(?,?,?,?,?)',(value['id'],workspace,identifier,encode(value),encode(dict(reviewer=stamp,expires_at_unix=expires))))
        db.execute('UPDATE activation_proposals SET latest_review=? WHERE workspace=? AND id=?',(value['id'],workspace,identifier));return value

    def review_record(self,db,workspace,identifier,proposal):
        row=db.execute('SELECT body,context FROM activation_reviews WHERE workspace=? AND id=? AND proposal=?',(workspace,identifier,proposal)).fetchone()
        if not row:raise Failure(404,'复核记录不可访问。','not_found')
        return json.loads(row['body']),json.loads(row['context'])

    def execute_check(self,db,actor,workspace,identifier,payload):
        value=self.check(db,actor,workspace,identifier,payload,'policy.execute');self.review_record(db,workspace,payload['review_id'],identifier);return value

    def execute(self,db,actor,workspace,identifier,payload):
        _,frozen=self.execute_check(db,actor,workspace,identifier,payload)
        existing=db.execute('SELECT body FROM activation_executions WHERE workspace=? AND proposal=?',(workspace,identifier)).fetchone()
        if existing:
            value=json.loads(existing[0])
            if value['review_id']!=payload['review_id']:raise Failure(409,'提案已有执行，请读取原执行回执。','version_conflict')
            return value
        self.current(db,workspace,frozen);review,context=self.review_record(db,workspace,payload['review_id'],identifier)
        if frozen['row']['latest_review']!=review['id'] or review['decision']!='approved':raise Failure(409,'当前最新复核未批准此提案。','version_conflict')
        if time.time()>=context['expires_at_unix']:raise Failure(409,'复核已过期，请重新核对并复核。','version_conflict')
        if self.access.guard(db,review['reviewer_id'],workspace,'policy.review')!=context['reviewer']:raise Failure(409,'复核者访问修订或测试用途依据已改变。','version_conflict')
        execution_id=uid();before=frozen['head'];head={k:v for k,v in before.items() if k!='version'};head.update(active_definition_version=frozen['context']['candidate_version'],last_activation_execution_id=execution_id)
        head['version']=dict(id=before['version']['id'],revision=before['version']['revision']+1,sha256=digest(head));self.contracts.definition('resources.schema.json','BusinessPolicyHead',head)
        db.execute('UPDATE policy_heads SET body=? WHERE workspace=? AND id=?',(encode(head),workspace,head['policy_id']))
        evidence=self.store.put(db,workspace,'policy_execution_evidence',dict(execution_id=execution_id,proposal_version=frozen['proposal']['version'],review_id=review['id'],head_before=before,head_after=head,sample=frozen['context']['sample'],observed_at=now(),mode='local_test_only'))
        source=dict(id=evidence['version']['id'],version=evidence['version'],origin='first_party',evidence_type='channel_receipt',external=frozen['proposal']['target'],observed_at=evidence['observed_at'],retention='approved_persistent',policy_ref=self.access.authority(db,workspace))
        value=dict(id=execution_id,proposal_version=frozen['proposal']['version'],review_id=review['id'],state='confirmed',cancel_requested=False,receipts=[dict(connection_id=frozen['proposal']['connection_id'],external_request_id=None,external_object=frozen['proposal']['target'],status='confirmed',observed_at=evidence['observed_at'],evidence=source)],problem=None)
        self.contracts.definition('common.schema.json','ActionExecution',value)
        db.execute('INSERT INTO activation_executions VALUES(?,?,?,?)',(execution_id,workspace,identifier,encode(value)));return value

    def execution(self,db,workspace,identifier):
        row=db.execute('SELECT body FROM activation_executions WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
        if not row:raise Failure(404,'执行回执不可访问。','not_found')
        return json.loads(row[0])

    def detail(self,db,workspace,identifier):
        frozen=self.frozen(db,workspace,identifier);review=None;review_context=None
        if frozen['row']['latest_review']:review,review_context=self.review_record(db,workspace,frozen['row']['latest_review'],identifier)
        row=db.execute('SELECT body FROM activation_executions WHERE workspace=? AND proposal=?',(workspace,identifier)).fetchone();execution=json.loads(row[0]) if row else None
        state='confirmed' if execution else 'awaiting_review';issue=''
        if not execution:
            try:
                self.current(db,workspace,frozen)
                if review:
                    if self.access.guard(db,review['reviewer_id'],workspace,'policy.review')!=review_context['reviewer']:raise Failure(409,'复核者访问修订已改变。','version_conflict')
                    state='review_expired' if time.time()>=review_context['expires_at_unix'] else review['decision']
            except Failure as error:state='stale';issue=error.detail
        return dict(proposal=frozen['proposal'],reason=frozen['context']['reason'],created_at=frozen['context']['created_at'],candidate=frozen['candidate'],sample=frozen['context']['sample'],head=frozen['head'],review=review,execution=execution,state=state,issue=issue,mode='local_test_only')

    def listing(self,db,actor,workspace,policy,limit,cursor):
        stamp=self.access.guard(db,actor,workspace,'policy.read');self.policies.head(db,workspace,policy)
        values=[]
        for row in db.execute('SELECT id FROM activation_proposals WHERE workspace=? AND policy=? ORDER BY created DESC,id DESC',(workspace,policy)):
            value=self.detail(db,workspace,row['id']);values.append(dict(version=value['proposal']['version'],reason=value['reason'],candidate_version=value['candidate']['version'],created_at=value['created_at'],state=value['state']))
        return self.store.page(db,actor,workspace,encode(dict(resource='policy_actions',policy=policy,limit=limit,access=stamp)),values,dict(id=policy,revision=1,sha256=digest(values)),limit,cursor)
