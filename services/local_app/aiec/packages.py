"""Source-bound package preparation and guarded reads; no inferred consent."""
import csv
import io
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
from .access import PolicyAccess
from .audiences import Audiences
from .conditions import evaluate,combine
from .service import Service
from .store import Failure,digest,encode,now
from .package_sources import PackageSources,version_refs,ALGORITHM,SCOPE as APPROVED_SCOPE
from .pipeline import unknown

ROOT=Path(__file__).resolve().parents[3]
FIXTURES=ROOT/'fixtures/audience-package-20261031'
SCOPE='local_synthetic_fixture_only'
NAMESPACE='explicit-fictional-audience-spec-example'
IDENTITIES={('SIM-A',),('SIM-B',),('SIM-C',),('SIM-D',)}
# Canonical bytes of the built-in fictional member example after CSV import.
MEMBER_SHA='d9ca23926aa7ad5659d12eee06a2c1e3e271e07413ea407dc563a6d6ea0f5400'
MEMBER_IDS={('U%03d' % n,) for n in range(1,6)}
MEMBER_ALGORITHM='synthetic-member-package-v1'
MAX_BYTES=8*1024*1024


def instant(value):
    try:
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        if parsed.tzinfo is None:raise ValueError('offset')
        return parsed.astimezone(timezone.utc)
    except (TypeError,ValueError):raise Failure(422,'许可到期时间需要明确时区。') from None


class Packages:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts
        self.access=PolicyAccess(store);self.audiences=Audiences(store,contracts);self.service=Service(store,contracts)
        self.sources=PackageSources(store,contracts)

    def basis_definition(self,member=False):
        if member:
            return dict(algorithm=MEMBER_ALGORITHM,scope=SCOPE,purpose='advertising',
                raw_csv_sha256=[MEMBER_SHA],identity_fields=['field_0'],identities=sorted(map(list,MEMBER_IDS)),
                formats=['csv','json'],external_destinations=False,
                explanation='仅用于随系统提供的五位虚构会员，可在本地测试文件及接口，不用于广告投放。')
        return dict(algorithm='synthetic-audience-package-v1',scope=SCOPE,purpose='advertising',
            raw_csv_sha256=sorted(digest((FIXTURES/name).read_bytes()) for name in ['consumers.csv','behaviors.csv']),
            consumer_namespace=NAMESPACE,identities=sorted(list(x) for x in IDENTITIES),
            formats=['csv','json'],external_destinations=False,
            explanation='只核验固定无真人合成资料的本机许可演练；不是实际个人同意或真实广告用途批准。')

    def initialize(self):
        self.sources.initialize()
        with self.store.connection() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS package_permissions(workspace TEXT,profile TEXT,head TEXT NOT NULL,PRIMARY KEY(workspace,profile));
                CREATE TABLE IF NOT EXISTS package_artifacts(workspace TEXT,artifact TEXT,package TEXT NOT NULL,PRIMARY KEY(workspace,artifact));''')
        self.register_fixture(False)
        self.register_fixture(True)

    def register_fixture(self,member):
        definition=self.basis_definition(member)
        with self.store.transaction() as db:
            for w in self.store.context(db)['workspaces']:
                key=('member_fixture_basis:' if member else 'package_fixture_basis:')+w['id'];row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
                if row:
                    old=self.store.object(db,w['id'],json.loads(row[0])['id'],'package_basis',json.loads(row[0]))[0]
                    if old['definition']==definition:continue
                value=self.store.put(db,w['id'],'package_basis',dict(definition=definition),origin='fictional')
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(value['version'])))

    def basis(self,db,w,member=False):
        row=db.execute('SELECT value FROM settings WHERE key=?',(('member_fixture_basis:' if member else 'package_fixture_basis:')+w,)).fetchone()
        if not row:raise Failure(503,'合成资料验证依据尚未配置。','capability_unverified')
        ref=json.loads(row[0]);value=self.sources.fixed(db,w,ref,'package_basis')[0]
        if value['definition']!=self.basis_definition(member):raise Failure(409,'合成来源验证实现已改变，请重新核对。','version_conflict')
        return value

    def qualify(self,db,w,ref,actor=None):
        approved=self.sources.qualify(db,w,ref,actor)
        if approved:return approved
        source,q,keys=self.audiences.source(db,w,ref)
        member=q.get('algorithm')=='member-profile-v1'
        if member:
            if keys!=['field_0'] or not q.get('tag_knowledge_version') or len(q.get('input_versions',[]))!=1:
                raise Failure(403,'只有系统内置的会员样例可用于本地导出测试。','policy_unconfirmed')
            tag_ref=q['input_versions'][0]
            tagged=self.sources.fixed(db,w,tag_ref,'dataset')[0]['snapshot']
            inputs=tagged.get('input_versions',[])
            if (tagged['kind']!='tagged_consumer' or len(inputs)!=2 or
                    q['consumer_namespace']!='members-'+inputs[0]['id']):
                raise Failure(403,'画像未绑定到原会员资料。','policy_unconfirmed')
            standard=self.sources.fixed(db,w,inputs[0],'dataset')[0]['snapshot']
            if standard['kind']!='standardized' or standard['base_kind']!='consumer':
                raise Failure(403,'请选择内置示例生成的用户画像。','policy_unconfirmed')
            wanted=MEMBER_IDS
        else:
            if keys!=['consumer_id'] or q['consumer_namespace']!=NAMESPACE:
                raise Failure(403,'此画像不属于固定合成资料，不能据本机演练授予广告用途。','policy_unconfirmed')
            wanted=IDENTITIES
        ids=[(next(c['cell']['value'] for c in r['cells'] if c['field_id']==keys[0]),) for r in source['records']]
        if len(ids)!=len(wanted) or set(ids)!=wanted:
            raise Failure(403,'合成资料身份集合不匹配；没有推断实际消费者许可。','policy_unconfirmed')
        basis=self.basis(db,w,member)
        expected=set(basis['definition']['raw_csv_sha256']);found=set();seen=set();pending=[ref];size=0
        while pending:
            item=pending.pop();key=encode(item)
            if key in seen:continue
            if len(seen)>=128:raise Failure(422,'包来源链超过128个固定对象。')
            seen.add(key);row=db.execute('SELECT kind,length(CAST(body AS BLOB)),length(content) FROM objects WHERE workspace=? AND id=?',(w,item['id'])).fetchone()
            if not row:raise Failure(404,'来源不可访问。','not_found')
            size+=row[1]+(row[2] or 0)
            if size>MAX_BYTES:raise Failure(413,'包来源及依据合计超过8MiB，没有截断。')
            if row[0]=='tag_knowledge':
                from .tag_knowledge import TagKnowledge
                if actor is None:raise Failure(403,'知识来源身份尚未核验。','forbidden')
                library=TagKnowledge(self.store,self.contracts);library.guard(db,actor,w)
                knowledge=library.read(db,w,item,current=True)['knowledge']
                if q.get('tag_knowledge_version')!=item or knowledge['snapshot_version'] not in source['snapshot']['input_versions']:
                    raise Failure(403,'知识版本未由该画像实际读取，不属于固定合成来源链。','policy_unconfirmed')
            elif member and row[0]=='connection_definition':
                connection=self.sources.fixed(db,w,item,'connection_definition')[0]
                if connection.get('connector')!='csv' or connection.get('credential_binding_id') is not None:
                    raise Failure(403,'测试包只接受内置会员示例的本地 CSV 来源。','policy_unconfirmed')
            elif row[0] not in ['dataset','policy','authority','artifact']:raise Failure(403,'此来源不在固定合成资料链中。','policy_unconfirmed')
            value,content=self.sources.fixed(db,w,item)
            origin=self.store.origin(db,w,item['id'])
            if origin not in ['first_party','fictional','unverified_upload']:raise Failure(403,'外部来源不能继承合成资料用途。','policy_unconfirmed')
            if content is not None:
                if digest(content)!=item['sha256'] or value.get('download_state')!='ready':raise Failure(409,'来源附件字节或读取状态已改变。','version_conflict')
                if value.get('expires_at') and instant(value['expires_at'])<=instant(now()):raise Failure(409,'来源附件已到期。','version_conflict')
                if value['media_type']=='text/csv':
                    if digest(content) not in expected:raise Failure(403,'上传内容与固定合成来源不同，未赋予广告用途。','policy_unconfirmed')
                    found.add(digest(content))
                elif value['media_type']!='application/json' or origin!='first_party':raise Failure(403,'来源附件不属于受控合成依据。','policy_unconfirmed')
            pending.extend(version_refs(value))
        if found!=expected:raise Failure(403,'缺少完整的固定合成来源依据。','policy_unconfirmed')
        # Namespace belongs to the verified profile. Never write it into the shared fixture basis.
        if member:basis=dict(basis,resolved_namespace=q['consumer_namespace'])
        return source,basis

    def head(self,db,w,profile):
        row=db.execute('SELECT head FROM package_permissions WHERE workspace=? AND profile=?',(w,profile)).fetchone()
        if not row:return None
        ref=json.loads(row[0]);return self.sources.fixed(db,w,ref,'package_permission')[0]

    def metadata(self,basis):
        if basis['definition']['algorithm']==MEMBER_ALGORITHM:
            return dict(scope=SCOPE,fixture_only=True,consumer_namespace=basis['resolved_namespace'],
                identity_fields=['field_0'],identities=sorted(map(list,MEMBER_IDS)),source_approval=None,
                source_decisions=[dict(identity=list(i),state='allow',evidence='内置虚构会员，仅限本地导出测试。') for i in sorted(MEMBER_IDS)],
                explanation=basis['definition']['explanation'])
        if basis['definition']['algorithm']!=ALGORITHM:
            return dict(scope=SCOPE,fixture_only=True,consumer_namespace=NAMESPACE,identity_fields=['consumer_id'],identities=sorted(list(x) for x in IDENTITIES),source_decisions=[dict(identity=list(i),state='allow',evidence='固定无真人合成资料，仅本机许可演练。') for i in sorted(IDENTITIES)],source_approval=None,explanation=basis['definition']['explanation'])
        grant=basis['definition']['grant']
        return dict(scope=APPROVED_SCOPE,fixture_only=grant['evidence_class']=='non_personal_test_source',consumer_namespace=grant['consumer_namespace'],identity_fields=grant['identity_fields'],identities=sorted(v['identity'] for v in grant['upstream_decisions']),source_decisions=grant['upstream_decisions'],source_approval={k:grant[k] for k in ['id','reviewed_by','reviewed_at','evidence_ref','expires_at','evidence_class']},explanation='按已登记的固定来源记录及逐项用途许可准备本机文件；记录人员的声明不自动证明真实消费者同意或渠道投放批准。')

    def source_context(self,db,actor,w,profile):
        self.access.guard(db,actor,w,'policy.read');value=self.store.object(db,w,profile,'dataset')[0]
        _,facts=self.sources.inspect(db,w,value['version'],actor)
        return dict(facts,source_record_registered=bool(db.execute('SELECT 1 FROM package_source_bases WHERE workspace=? AND profile=?',(w,profile)).fetchone()))

    def setup(self,db,actor,w,profile):
        self.access.guard(db,actor,w,'policy.read');source=self.store.object(db,w,profile,'dataset')[0]
        _,basis=self.qualify(db,w,source['version'],actor);permission=self.head(db,w,profile)
        return dict(profile_version=source['version'],basis_version=basis['version'],**self.metadata(basis),permission=permission,
            rules=[json.loads(x[0]) for x in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=\'audience_definition\' ORDER BY created DESC',(w,)) if json.loads(x[0])['profile_version']==source['version'] and self.audiences.head(db,w,json.loads(x[0])['audience_id'])['version']==json.loads(x[0])['version']],
            formats=['csv','json'])

    def permission(self,db,actor,w,payload):
        self.access.guard(db,actor,w,'policy.execute');self.contracts.definition('local-packages.schema.json','PermissionInput',payload)
        _,basis=self.qualify(db,w,payload['profile_version'],actor);old=self.head(db,w,payload['profile_version']['id'])
        if payload['basis_version']!=basis['version'] or payload['expected_version']!=(old['version'] if old else None):raise Failure(409,'来源依据或许可版本已改变，请重新核对。','version_conflict')
        meta=self.metadata(basis);decisions=payload['decisions'];ids=[tuple(x['identity']) for x in decisions];wanted={tuple(i) for i in meta['identities']}
        if len(ids)!=len(wanted) or len(set(ids))!=len(ids) or set(ids)!=wanted:raise Failure(422,'逐项覆盖全部固定来源身份，不能重复、补造或遗漏。')
        upstream={tuple(v['identity']):v['state'] for v in meta['source_decisions']}
        if any(v['state']=='allow' and upstream[tuple(v['identity'])]!='allow' for v in decisions):raise Failure(403,'来源中的未知、拒绝或撤回不能由本机选择改为允许。','policy_unconfirmed')
        expiry=instant(payload['expires_at']);clock=instant(now())
        if not clock<expiry<=clock+timedelta(days=7):raise Failure(422,'本机逐项许可到期须在未来7天内。')
        if meta['source_approval'] and expiry>instant(meta['source_approval']['expires_at']):raise Failure(422,'本机许可不能晚于来源批准记录到期时间。')
        value=self.store.put(db,w,'package_permission',dict(profile_version=payload['profile_version'],basis_version=basis['version'],scope=meta['scope'],fixture_only=meta['fixture_only'],
            purpose='advertising',decisions=decisions,expires_at=payload['expires_at'],previous_version=old['version'] if old else None,created_by=actor,created_at=now()),origin='fictional' if meta['fixture_only'] else 'first_party')
        db.execute('INSERT INTO package_permissions VALUES(?,?,?) ON CONFLICT(workspace,profile) DO UPDATE SET head=excluded.head',(w,payload['profile_version']['id'],encode(value['version'])))
        return dict(permission_version=value['version'])

    def permit(self,db,actor,w,profile):
        self.access.guard(db,actor,w,'policy.read');source,basis=self.qualify(db,w,profile,actor);permission=self.head(db,w,profile['id'])
        meta=self.metadata(basis)
        if not permission or permission['basis_version']!=basis['version'] or permission['scope']!=meta['scope'] or permission['profile_version']!=profile or instant(permission['expires_at'])<=instant(now()):
            raise Failure(403,'缺少当前有效的来源及逐项许可；没有推断真实广告许可。','policy_unconfirmed')
        return source,basis,permission

    def prepare(self,db,actor,w,payload):
        self.access.guard(db,actor,w,'policy.execute')
        self.contracts.input('prepareAudiencePackage',payload)
        if payload['purpose']!='advertising':raise Failure(403,'定向包保持advertising用途。','policy_unconfirmed')
        if payload['destination'] is not None:raise Failure(403,'当前来源记录只限本机文件/鉴权API，不能指定外部目的地。','policy_unconfirmed')
        if payload['format'] not in ['csv','json']:raise Failure(409,'渠道专用格式和目的地能力尚未核验。','capability_unverified')
        rule,source,_=self.audiences.execution(db,w,dict(audience_version=payload['audience_version'],calculation_mode='evaluation',purpose='analytics'))
        if rule['profile_version']!=payload['profile_snapshot']:raise Failure(409,'圈选规则与请求画像不是同一版本。','version_conflict')
        _,basis,permission=self.permit(db,actor,w,payload['profile_snapshot']);meta=self.metadata(basis);decisions={tuple(x['identity']):x['state'] for x in permission['decisions']};upstream={tuple(x['identity']):x['state'] for x in meta['source_decisions']};selected=[];excluded=[];unknown_count=unmatched=0
        fields={f['id']:f for f in rule['fields']}
        for record in source['records']:
            cells={x['field_id']:x['cell'] for x in record['cells']};identity=tuple(cells[k]['value'] for k in meta['identity_fields'])
            groups=[combine([evaluate(c,cells.get(c['field'],unknown(fields[c['field']]['type'],'此画像未观察该字段。')))[0] for c in group['conditions']],group['combine']) for group in rule['rules']['groups']]
            outcome=combine(groups,rule['rules']['combine'])
            if outcome is None:unknown_count+=1;continue
            if not outcome:unmatched+=1;continue
            state=decisions.get(identity,'unknown')
            if state=='unknown':raise Failure(403,'命中对象的用途许可未知，整次未准备，没有当作0或拒绝。','policy_unconfirmed')
            if state=='allow' and upstream.get(identity)!='allow':raise Failure(403,'来源中的该身份尚未允许导出。','policy_unconfirmed')
            (selected if state=='allow' else excluded).append(dict(identity=list(identity),state=state))
        refs=[payload['audience_version'],payload['profile_snapshot'],basis['version'],permission['version']]
        return dict(refs=refs,rule=rule,permission=permission,basis=basis,metadata=meta,members=selected,excluded=excluded,condition_unknown=unknown_count,condition_unmatched=unmatched,payload=payload)

    def calculate(self,context,check):
        check();payload=context['payload'];meta=context['metadata'];members=[dict(zip(meta['identity_fields'],x['identity']),consumer_namespace=meta['consumer_namespace'],usage_scope=meta['scope']) for x in context['members']]
        if payload['format']=='csv':
            texts=meta['identity_fields']+[text for member in members for text in member.values()]
            if any(any(ord(c)<32 or ord(c)==127 for c in text) or text.lstrip().startswith(('=','+','-','@')) for text in texts):raise Failure(422,'原标识、列名或命名空间含电子表格公式/控制字符；CSV未生成，可选JSON保留原始标识。')
            stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=meta['identity_fields']+['consumer_namespace','usage_scope'],lineterminator='\n');writer.writeheader()
            for member in members:check();writer.writerow(member)
            content=stream.getvalue().encode('utf-8');media='text/csv'
        else:
            content=encode(dict(fixture_only=meta['fixture_only'],usage_scope=meta['scope'],consumer_namespace=meta['consumer_namespace'],identity_fields=meta['identity_fields'],audience_version=payload['audience_version'],profile_snapshot=payload['profile_snapshot'],permission_version=context['permission']['version'],members=members)).encode();media='application/json'
        if len(content)>MAX_BYTES:raise Failure(413,'包文件超过8MiB，整次未发布。')
        check();return dict(context=context,content=content,media_type=media)

    def publish(self,db,actor,w,payload,prepared):
        context=self.prepare(db,actor,w,payload)
        if context['refs']!=prepared['context']['refs']:raise Failure(409,'处理期间来源或许可已改变，整次未发布。','version_conflict')
        meta=context['metadata'];origin='fictional' if meta['fixture_only'] else self.store.origin(db,w,payload['profile_snapshot']['id']);refs=context['refs'];artifact=self.service.artifact(db,w,prepared['content'],prepared['media_type'],refs,origin=origin);provenance=self.service.provenance(db,w,refs,payload['audience_version'])
        provenance['gaps'].append(meta['explanation'])
        value=self.store.put(db,w,'audience_package',dict(audience_version=payload['audience_version'],profile_snapshot=payload['profile_snapshot'],permission_version=context['permission']['version'],basis_version=context['basis']['version'],
            eligible=len(context['members']),excluded=len(context['excluded']),members=context['members'],excluded_members=context['excluded'],condition_unknown=context['condition_unknown'],condition_unmatched=context['condition_unmatched'],
            fixture_only=meta['fixture_only'],usage_scope=meta['scope'],identity_fields=meta['identity_fields'],consumer_namespace=meta['consumer_namespace'],source_approval=meta['source_approval'],format=payload['format'],destination=None,artifact=artifact,provenance=provenance,created_at=now()),origin=origin)
        db.execute('INSERT INTO package_artifacts VALUES(?,?,?)',(w,artifact['version']['id'],value['version']['id']))
        result=dict(requirement_id='REQ-006',operation_id='prepareAudiencePackage',data=dict(package_version=value['version'],eligible=value['eligible'],excluded=value['excluded'],artifact=artifact,provenance=provenance))
        self.contracts.definition('marketing.schemas.json','prepareAudiencePackageResult',result)
        return result,value['version']

    def readable(self,db,actor,w,value):
        self.sources.fixed(db,w,value['version'],'audience_package')
        _,basis,permission=self.permit(db,actor,w,value['profile_snapshot']);states={tuple(x['identity']):x['state'] for x in permission['decisions']}
        if any(states.get(tuple(x['identity']))!='allow' for x in value['members']):raise Failure(403,'包内标识的许可已撤回、拒绝或未知，文件不可继续读取。','policy_unconfirmed')
        if value['permission_version']!=permission['version'] or value['basis_version']!=basis['version']:raise Failure(409,'包的用途依据已更新，请重新准备固定版本。','version_conflict')
        self.audiences.definition(db,w,value['audience_version']);self.store.object(db,w,value['profile_snapshot']['id'],'dataset',value['profile_snapshot'])

    def artifact_access(self,db,actor,w,artifact):
        row=db.execute('SELECT package FROM package_artifacts WHERE workspace=? AND artifact=?',(w,artifact['version']['id'])).fetchone()
        if not row:return None
        value=self.store.object(db,w,row[0],'audience_package')[0];self.readable(db,actor,w,value)
        _,content=self.store.object(db,w,artifact['version']['id'],'artifact',value['artifact']['version'])
        if artifact!=value['artifact'] or content is None or digest(content)!=artifact['version']['sha256'] or len(content)!=artifact['byte_length']:
            raise Failure(409,'固定包文件与保存的版本或字节不一致。','version_conflict')
        return ('aiec-synthetic-audience.' if value['fixture_only'] else 'aiec-audience-package.')+value['format']

    def read(self,db,actor,w,identifier):
        value=self.store.object(db,w,identifier,'audience_package')[0];self.readable(db,actor,w,value);return value
