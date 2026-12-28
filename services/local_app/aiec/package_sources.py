"""Operator-installed source records bind an export grant to exact observed inputs.

This records the supplied authority assertion; it does not infer real consent from
analytics or accept an HTTP caller's declaration as a new source authority.
"""
import copy
import json
from pathlib import Path
from datetime import datetime,timezone
from .audiences import Audiences
from .json_records import protected_file,unique_object
from .store import Failure,digest,encode

ALGORITHM='approved-package-source-v1'
SCOPE='approved_source_local_export_only'
MAX_BYTES=8*1024*1024


def instant(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        if result.tzinfo is None:raise ValueError()
        return result.astimezone(timezone.utc)
    except (ValueError,TypeError,AttributeError):raise Failure(422,'来源批准时间必须包含明确时区。') from None


def version_refs(value):
    if isinstance(value,dict):
        if set(value)=={'id','revision','sha256'}:yield value
        else:
            for child in value.values():yield from version_refs(child)
    elif isinstance(value,list):
        for child in value:yield from version_refs(child)


def reject_constant(value):
    raise ValueError('Nonfinite JSON constant: '+value)


class PackageSources:
    def __init__(self,store,contracts,profile=None):
        self.store,self.contracts=store,contracts
        path=profile if profile is not None else getattr(store,'package_authority_profile',None)
        self.path=Path(path).absolute() if path is not None else None

    def records(self):
        if self.path is None:return []
        try:
            value=json.loads(protected_file(self.path,1024*1024),object_pairs_hook=unique_object,parse_constant=reject_constant)
            encode(value).encode('utf-8')
            self.contracts.definition('local-packages.schema.json','SourceApprovalProfile',value)
            keys=[(v['workspace'],v['profile_version']['id']) for v in value['grants']]
            if len(set(keys))!=len(keys) or len({v['id'] for v in value['grants']})!=len(keys):raise ValueError('Duplicate source')
            for grant in value['grants']:
                if instant(grant['reviewed_at'])>datetime.now(timezone.utc):raise ValueError('Future review')
                instant(grant['expires_at'])
                if any(not grant[k].strip() or '\x00' in grant[k] for k in ['reviewed_by','evidence_ref','consumer_namespace']):raise ValueError('Missing review')
                if any(v['state']=='allow' and not v['evidence'].strip() for v in grant['upstream_decisions']):raise ValueError('Missing source evidence')
            return value['grants']
        except (OSError,ValueError,TypeError,Failure):raise Failure(503,'受控来源批准记录不可用；没有放宽导出用途。','capability_unverified') from None

    def fixed(self,db,w,ref,kind=None):
        value,content=self.store.object(db,w,ref['id'],kind,ref)
        if self.store.origin(db,w,ref['id']) not in ['first_party','fictional','unverified_upload','vendor_test_api','vendor_api']:raise Failure(403,'固定来源或许可已撤回，不能继续读取。','policy_unconfirmed')
        if content is not None:
            if digest(content)!=ref['sha256'] or len(content)!=value.get('byte_length') or value.get('download_state')!='ready':raise Failure(409,'来源附件字节或读取状态与固定版本不同。','version_conflict')
            if value.get('expires_at') and instant(value['expires_at'])<=datetime.now(timezone.utc):raise Failure(403,'来源附件已到期。','policy_unconfirmed')
        else:
            body=copy.deepcopy({k:v for k,v in value.items() if k!='version'})
            if 'snapshot' in body and 'version' in body['snapshot']:
                if body['snapshot'].pop('version')!=ref:raise Failure(409,'来源快照的固定版本指针不同。','version_conflict')
            if digest(body)!=ref['sha256']:raise Failure(409,'来源内容与固定版本摘要不同。','version_conflict')
        return value,content

    def inspect(self,db,w,ref,actor):
        source,quality,keys=Audiences(self.store,self.contracts).source(db,w,ref)
        if not 1<=len(keys)<=10 or len(set(keys))!=len(keys) or set(keys)&{'consumer_namespace','usage_scope'}:raise Failure(422,'导出身份字段需唯一，且不能与命名空间或用途列重名。')
        namespace=quality['consumer_namespace']
        if not isinstance(namespace,str) or not namespace.strip() or len(namespace)>200 or any(ord(c)<32 or ord(c)==127 for c in namespace):raise Failure(422,'消费者命名空间需明确且不能含控制字符。')
        identities=[]
        for record in source['records']:
            cells={v['field_id']:v['cell'] for v in record['cells']}
            if any(k not in cells or cells[k]['state']!='known' or not isinstance(cells[k]['value'],str) or not 1<=len(cells[k]['value'])<=100 or '\x00' in cells[k]['value'] for k in keys):raise Failure(422,'每条导出画像需保留完整、已知的原始身份字段；没有补造标识。')
            identities.append([cells[k]['value'] for k in keys])
        if len({tuple(i) for i in identities})!=len(identities):raise Failure(422,'画像存在重复或冲突身份，需先核对来源后导出。')
        seen=set();pending=[ref];size=0;lineage=[]
        while pending:
            item=pending.pop();signature=encode(item)
            if signature in seen:continue
            if len(seen)>=128:raise Failure(413,'来源链超过128个固定对象，未部分认可。')
            seen.add(signature);row=db.execute('SELECT kind,length(CAST(body AS BLOB)),length(content) FROM objects WHERE workspace=? AND id=?',(w,item['id'])).fetchone()
            if not row:raise Failure(404,'来源不可访问。','not_found')
            size+=row[1]+(row[2] or 0)
            if size>MAX_BYTES:raise Failure(413,'来源及依据合计超过8MiB，未截断。')
            if row[0] not in ['dataset','policy','authority','artifact','tag_knowledge','connection_definition','connection_test','credential_binding','network_authority']:raise Failure(403,'此来源类型尚无导出依据核对路径。','policy_unconfirmed')
            value,content=self.fixed(db,w,item);origin=self.store.origin(db,w,item['id'])
            if origin not in ['first_party','fictional','unverified_upload','vendor_test_api','vendor_api']:raise Failure(403,'来源已撤回或类别尚未取得导出核对依据。','policy_unconfirmed')
            if row[0]=='tag_knowledge':
                from .tag_knowledge import TagKnowledge
                library=TagKnowledge(self.store,self.contracts);library.guard(db,actor,w);knowledge=library.read(db,w,item,current=True)['knowledge']
                if quality.get('tag_knowledge_version')!=item or knowledge['snapshot_version'] not in source['snapshot']['input_versions']:raise Failure(403,'标签知识未由该画像实际读取。','policy_unconfirmed')
            observation=db.execute('SELECT body FROM source_observations WHERE id=?',(item['id'],)).fetchone()
            observed=json.loads(observation[0]) if observation else None
            if observed is not None:
                if observed.get('retention')!='approved_persistent':raise Failure(403,'来源当前没有持续保留和导出核对依据。','policy_unconfirmed')
                pending.extend(version_refs(observed))
            lineage.append(dict(version=item,kind=row[0],origin=origin,object_metadata_sha256=digest(value),current_observation_sha256=digest(observed) if observed is not None else None));pending.extend(version_refs(value))
        lineage.sort(key=lambda v:encode(v['version']))
        return source,dict(profile_version=ref,consumer_namespace=namespace,identity_fields=keys,identities=sorted(identities),lineage_sha256=digest(lineage),lineage=lineage,input_bytes=size,advertising_permission_granted=False)

    def initialize(self):
        with self.store.connection() as db:db.execute('CREATE TABLE IF NOT EXISTS package_source_bases(workspace TEXT NOT NULL,profile TEXT NOT NULL,ref TEXT NOT NULL,PRIMARY KEY(workspace,profile))')
        records=self.records()
        if not records:return
        with self.store.transaction() as db:
            context=self.store.context(db)
            for grant in records:
                if not grant['active'] or instant(grant['expires_at'])<=datetime.now(timezone.utc):continue
                self.validate_grant(db,grant,context['actor']);definition=dict(algorithm=ALGORITHM,grant=grant)
                row=db.execute('SELECT ref FROM package_source_bases WHERE workspace=? AND profile=?',(grant['workspace'],grant['profile_version']['id'])).fetchone()
                if row and self.fixed(db,grant['workspace'],json.loads(row[0]),'package_basis')[0]['definition']==definition:continue
                value=self.store.put(db,grant['workspace'],'package_basis',dict(definition=definition),origin='fictional' if grant['evidence_class']=='non_personal_test_source' else 'first_party')
                db.execute('INSERT OR REPLACE INTO package_source_bases VALUES(?,?,?)',(grant['workspace'],grant['profile_version']['id'],encode(value['version'])))
                self.store.audit(db,context['actor'],grant['workspace'],'package.source_record_registered',value['version']['id'])

    def validate_grant(self,db,grant,actor):
        source,facts=self.inspect(db,grant['workspace'],grant['profile_version'],actor)
        if any(grant[k]!=facts[k] for k in ['profile_version','consumer_namespace','identity_fields','lineage_sha256']):raise Failure(409,'来源批准记录与画像、命名空间或完整来源链不同。','version_conflict')
        identities=[v['identity'] for v in grant['upstream_decisions']]
        if len(identities)!=len(facts['identities']) or len({tuple(v) for v in identities})!=len(identities) or sorted(identities)!=facts['identities']:raise Failure(422,'来源记录需逐项覆盖全部身份，不得遗漏、重复或追加。')
        return source,facts

    def qualify(self,db,w,ref,actor):
        row=db.execute('SELECT ref FROM package_source_bases WHERE workspace=? AND profile=?',(w,ref['id'])).fetchone()
        if not row:return None
        basis=self.fixed(db,w,json.loads(row[0]),'package_basis')[0];stored=basis['definition']['grant']
        current=next((g for g in self.records() if g['workspace']==w and g['profile_version']==ref and g['id']==stored['id']),None)
        if not current or not current['active'] or instant(current['expires_at'])<=datetime.now(timezone.utc):raise Failure(403,'来源批准记录缺失、撤回或到期，不能继续导出或读取旧包。','policy_unconfirmed')
        if current!=stored:raise Failure(409,'来源批准记录已改变，需重新登记并核对逐项许可。','version_conflict')
        source,_=self.validate_grant(db,current,actor);return source,basis
