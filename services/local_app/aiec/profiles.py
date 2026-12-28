"""Fixed profile inputs, observed computation, and transaction-bound publication."""
import json
from datetime import datetime,timezone
from .store import Failure,encode
from .conditions import instant
from .profile_compute import validate_profile_policy,calculate_profiles,MAX_BYTES,MAX_EVENTS,MAX_CONSUMERS
from .profile_schedule import validate_schedule


class Profiles:
    def __init__(self,store,contracts,clock=None):
        self.store,self.contracts=store,contracts
        self.clock=clock or (lambda:datetime.now(timezone.utc))

    def execution(self,db,workspace,payload,actor=None):
        if payload['purpose']!='analytics' or payload['calculation_mode']!='evaluation':
            raise Failure(403,'画像当前仅允许本地analytics/evaluation试算。','policy_unconfirmed')
        validate_schedule(payload['schedule'])
        if payload.get('tag_knowledge_version'):
            from .tag_knowledge import TagKnowledge
            if actor is None:raise Failure(403,'标签知识画像需要已核验的处理身份。','forbidden')
            knowledge=TagKnowledge(self.store,self.contracts);knowledge.guard(db,actor,workspace)
            knowledge.profile_source(db,workspace,payload['tag_knowledge_version'],payload['tag_versions'])
        policy,_=self.store.object(db,workspace,payload['profile_rule_version']['id'],'policy',payload['profile_rule_version'])
        if policy['definition']['kind']!='profile':raise Failure(422,'画像关联规则版本类型不匹配。')
        definition=policy['definition'];validate_profile_policy(definition)
        if definition.get('profile_mode') == 'members':
            if payload['behavior_versions'] or not payload.get('tag_knowledge_version') or len(payload['tag_versions']) != 1:
                raise Failure(422, '会员画像需要一份已入库的用户标签，不可混入行为记录。')
        elif not payload['behavior_versions']:
            raise Failure(422, '行为画像需要选择行为明细，请先导入或改用会员画像。')
        elif instant(definition['data_as_of'])>instant(self.clock().isoformat()):
            raise Failure(422,'行为资料截至晚于处理时刻，不能伪造未来事实。')
        groups={};used=0;tag_fields=set()
        for name,expected,base,field_name,key_name in [('tags','tagged_consumer','consumer','tag_fields','tag_identity_fields'),('behaviors','standardized','behavior','behavior_fields','behavior_identity_fields')]:
            refs=payload['tag_versions' if name=='tags' else 'behavior_versions']
            if len({r['id'] for r in refs})!=len(refs):raise Failure(422,'画像不能重复引用同一来源版本。')
            sources=[];mapping_ref=None;tag_rule=None;count=0
            for ref in refs:
                source,_=self.store.object(db,workspace,ref['id'],'dataset',ref);snapshot=source['snapshot']
                if snapshot['kind']!=expected or snapshot['base_kind']!=base or snapshot['state']=='quarantined':
                    raise Failure(422,'画像需要可用的消费者标签和标准化行为版本。')
                if snapshot['fields']!=definition[field_name]:raise Failure(422,'来源字段与画像规则固定的字段定义不同，请重新核对规则。')
                if mapping_ref and snapshot['mapping_version']!=mapping_ref:raise Failure(422,'同类来源须使用相同字段映射与身份口径，不能猜测跨映射身份。')
                mapping_ref=snapshot['mapping_version'];mapping,_=self.store.object(db,workspace,mapping_ref['id'],'policy',mapping_ref)
                if mapping['definition']['identity_fields']!=definition[key_name]:raise Failure(422,'画像规则的共同唯一键与来源映射不符。')
                if name=='tags':
                    if tag_rule and tag_rule!=snapshot['provenance']['rule_version']:raise Failure(422,'合并标签来源须来自同一固定标签规则版本。')
                    tag_rule=snapshot['provenance']['rule_version']
                _,content=self.store.object(db,workspace,snapshot['quality_artifact']['version']['id'],'artifact',snapshot['quality_artifact']['version'])
                used+=len(content)+len(encode(source['records']).encode());count+=len(source['records'])
                if used>MAX_BYTES or count>(MAX_CONSUMERS if name=='tags' else MAX_EVENTS):raise Failure(422,'本地画像最多500个标签输入记录、5000个事件，输入及上游质量依据合计8MiB；没有截断。')
                try:quality=json.loads(content)
                except (ValueError,TypeError):raise Failure(422,'来源质量依据不是可读取的固定JSON。') from None
                if name=='tags':
                    if quality.get('algorithm') not in ['typed-cell-tag-rules-v1','typed-cell-tag-rules-v2']:raise Failure(422,'此标签生产者尚无本地可核对的逐标签元数据。')
                    tag_fields.update(t['field_id'] for row in quality['rows'] for t in row['tags'])
                source['quality']=quality;sources.append(source)
            groups[name]=sources
        return dict(policy=policy,tag_field_ids=tag_fields,**groups)

    @staticmethod
    def refs(payload):
        return payload['tag_versions']+payload['behavior_versions']+[payload['profile_rule_version']]+([payload['tag_knowledge_version']] if payload.get('tag_knowledge_version') else [])

    def prepare(self,db,workspace,payload,actor=None):
        self.execution(db,workspace,payload,actor)
        return self.refs(payload)

    def submit(self,db,actor,workspace,payload,refs):
        if payload['schedule']['frequency']=='manual':return self.store.new_job(db,actor,workspace,'refreshProfiles',payload,refs)
        from .profile_plans import ProfilePlans
        return ProfilePlans(self).create(db,actor,workspace,payload,refs)

    def assert_current(self,db,workspace,job_id):
        row=db.execute('SELECT body FROM profile_occurrences WHERE job=?',(job_id,)).fetchone()
        if row:
            from .profile_plans import ProfilePlans
            ProfilePlans(self).assert_current(db,workspace,job_id,json.loads(row['body']))

    def tick(self):
        from .profile_plans import ProfilePlans
        return ProfilePlans(self).tick()

    def retry(self,db,actor,workspace,job,payload):
        refs=self.prepare(db,workspace,payload,actor)
        row=db.execute('SELECT body FROM profile_occurrences WHERE job=?',(job['id'],)).fetchone()
        if not row:return self.store.new_job(db,actor,workspace,'refreshProfiles',payload,refs,job['id'])
        from .profile_plans import ProfilePlans
        return ProfilePlans(self).retry(db,actor,workspace,job,payload,refs,json.loads(row['body']))

    def finished(self,db,job,state):
        row=db.execute('SELECT body FROM profile_occurrences WHERE job=?',(job['id'],)).fetchone()
        if row:
            from .profile_plans import ProfilePlans
            ProfilePlans(self).finished(db,job,state,json.loads(row['body']))

    def calculate(self,execution,check):
        return calculate_profiles(execution,check,self.clock().isoformat())

    def publish(self,db,workspace,payload,prepared,job_id):
        from .service import Service
        self.assert_current(db,workspace,job_id);row,_=self.store.job(db,workspace,job_id);execution=self.execution(db,workspace,payload,row['actor'])
        refs=self.refs(payload)
        service=Service(self.store,self.contracts);provenance=service.provenance(db,workspace,refs,payload['profile_rule_version'])
        if prepared['quality']['algorithm'] == 'member-profile-v1':
            provenance['gaps'].append('仅依据本批用户资料及标签生成画像，未导入用户行为，不能据此推断行为或营销许可。')
        else:
            provenance['gaps'].append('行为窗口仅限定所选行为；标签事实保留原范围。画像为可核对事实，不推断心理、年龄或营销许可。')
        quality=dict(prepared['quality'])
        if payload.get('tag_knowledge_version'):quality['tag_knowledge_version']=payload['tag_knowledge_version']
        artifact=service.artifact(db,workspace,encode(quality).encode(),'application/json',refs)
        snapshot=dict(workspace_id=workspace,name=execution['tags'][0]['snapshot']['name'][:180]+' / 消费者画像',kind='profile',base_kind='consumer',state='partial' if prepared['partial'] else 'ready',mapping_version=execution['tags'][0]['snapshot']['mapping_version'],fields=prepared['fields'],input_count=dict(state='known',value=quality['tag_record_count']),accepted_count=dict(state='known',value=quality['updated_count']),rejected_count=dict(state='known',value=quality['rejected_record_count']),quality_artifact=artifact,input_versions=refs,provenance=provenance,created_for='analytics',evaluation_only=True)
        wrapper=self.store.put(db,workspace,'dataset',dict(snapshot=snapshot,records=prepared['records']),origin=self.store.origin(db,workspace,refs[0]['id']))
        snapshot['version']=wrapper['version'];wrapper['snapshot']=snapshot
        self.contracts.definition('resources.schema.json','DatasetSnapshot',snapshot)
        for record in prepared['records']:self.contracts.definition('resources.schema.json','DatasetRecord',record)
        db.execute('UPDATE objects SET body=? WHERE id=?',(encode(wrapper),wrapper['version']['id']))
        result=dict(requirement_id='REQ-004',operation_id='refreshProfiles',data=dict(profile_snapshot=wrapper['version'],updated_count=quality['updated_count'],failed_count=quality['failed_count'],provenance=provenance))
        self.contracts.definition('marketing.schemas.json','refreshProfilesResult',result)
        return result,wrapper['version']
