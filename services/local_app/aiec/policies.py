"""Immutable rule definitions and durable, separate control heads."""
import json
from .pipeline import validate_policy
from .service import Service, require_analytics
from .store import Failure, digest, encode, now, uid


class Policies:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts

    @staticmethod
    def new_head(value,old=None):
        head=dict(policy_id=old['policy_id'] if old else value['version']['id'],kind=value['definition']['kind'],
            latest_definition_version=value['version'],active_definition_version=old['active_definition_version'] if old else None,
            last_activation_execution_id=old['last_activation_execution_id'] if old else None)
        head['version']=dict(id=old['version']['id'] if old else uid(),revision=old['version']['revision']+1 if old else 1,sha256=digest(head))
        return head

    def initialize(self):
        # Legacy definitions were all initial, immutable objects. Recover the exact head
        # already returned in the create receipt; never rewrite those objects or receipts.
        with self.store.transaction() as db:
            for row in db.execute("SELECT o.workspace,o.body FROM objects o LEFT JOIN policy_versions v ON v.workspace=o.workspace AND v.object_id=o.id WHERE o.kind='policy' AND v.object_id IS NULL ORDER BY o.created,o.id").fetchall():
                value=json.loads(row['body']);workspace=row['workspace']
                if value['version']['revision']!=1:raise RuntimeError('Rule history is incomplete; restore its policy side tables before starting')
                cached=db.execute("SELECT reply FROM commands WHERE workspace=? AND operation='createBusinessPolicy' AND json_extract(reply,'$.definition.version.id')=?",(workspace,value['version']['id'])).fetchone()
                head=json.loads(cached[0])['head'] if cached else self.new_head(value)
                self.contracts.definition('resources.schema.json','BusinessPolicyHead',head)
                if head['kind']!=value['definition']['kind'] or head['latest_definition_version']!=value['version'] or head['policy_id']!=value['version']['id'] or head['version']['sha256']!=digest({k:v for k,v in head.items() if k!='version'}):raise RuntimeError('Legacy rule receipt does not match its immutable definition')
                self.save_head(db,workspace,head,1,value['version']['id'],create=True)

    def references(self,db,workspace,definition):
        if definition['kind']=='standardization':
            for item in definition['imputations']:
                if item['method']!='median':continue
                ref=item['reference_snapshot']
                # Saving/reading rule metadata does not need to decode reference rows.
                row=db.execute("SELECT json_extract(body,'$.version') AS version FROM objects WHERE workspace=? AND id=? AND kind='dataset'",(workspace,ref['id'])).fetchone()
                if not row:raise Failure(404,'参考快照不可访问。','not_found')
                if json.loads(row['version'])!=ref:raise Failure(409,'参考快照版本或摘要已改变。','version_conflict')

    def definition(self,db,workspace,payload):
        require_analytics(payload['purpose']);name=payload['name'].strip()
        if not name:raise Failure(422,'规则名称不能为空白。')
        validate_policy(payload['definition']);self.references(db,workspace,payload['definition'])
        return name

    def save_head(self,db,workspace,head,sequence,object_id,create=False):
        self.contracts.definition('resources.schema.json','BusinessPolicyHead',head)
        if create:db.execute('INSERT INTO policy_heads VALUES(?,?,?)',(workspace,head['policy_id'],encode(head)))
        else:db.execute('UPDATE policy_heads SET body=? WHERE workspace=? AND id=?',(encode(head),workspace,head['policy_id']))
        db.execute('INSERT INTO policy_versions VALUES(?,?,?,?)',(workspace,head['policy_id'],sequence,object_id))

    def head(self,db,workspace,identifier):
        row=db.execute('SELECT body FROM policy_heads WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
        if not row:raise Failure(404,'规则不可访问。','not_found')
        return json.loads(row[0])

    def read(self,db,workspace,identifier,sequence=None):
        head=self.head(db,workspace,identifier)
        if sequence is None:ref=head['latest_definition_version']
        else:
            row=db.execute('SELECT object_id FROM policy_versions WHERE workspace=? AND policy=? AND sequence=?',(workspace,identifier,sequence)).fetchone()
            if not row:raise Failure(404,'规则历史版本不可访问。','not_found')
            value,_=self.store.object(db,workspace,row[0],'policy');ref=value['version']
        value,_=self.store.object(db,workspace,ref['id'],'policy',ref)
        self.references(db,workspace,value['definition'])
        return dict(definition=value,head=head)

    def fixed(self,db,workspace,identifier):
        row=db.execute('SELECT policy,sequence FROM policy_versions WHERE workspace=? AND object_id=?',(workspace,identifier)).fetchone()
        if not row:raise Failure(404,'固定规则版本不可访问。','not_found')
        return self.read(db,workspace,row['policy'],row['sequence'])

    def create(self,db,actor,workspace,payload):
        name=self.definition(db,workspace,payload)
        value=self.store.put(db,workspace,'policy',dict(workspace_id=workspace,name=name,definition=payload['definition'],created_at=now(),created_by=actor,
            provenance=Service(self.store,self.contracts).provenance(db,workspace)))
        head=self.new_head(value);self.save_head(db,workspace,head,1,value['version']['id'],True)
        return dict(definition=value,head=head)

    def revise(self,db,actor,workspace,identifier,payload):
        require_analytics(payload['purpose']);head=self.head(db,workspace,identifier)
        if head['latest_definition_version']!=payload['expected_version']:raise Failure(409,'规则已有新草稿，请查看最新版本并核对当前编辑。','version_conflict')
        name=self.definition(db,workspace,payload)
        if payload['definition']['kind']!=head['kind']:raise Failure(422,'同一规则不能更改种类；请另存新规则。')
        sequence=payload['expected_version']['revision']+1
        value=self.store.put(db,workspace,'policy',dict(workspace_id=workspace,name=name,definition=payload['definition'],created_at=now(),created_by=actor,
            provenance=Service(self.store,self.contracts).provenance(db,workspace)),revision=sequence)
        updated=self.new_head(value,head);self.save_head(db,workspace,updated,sequence,value['version']['id'])
        return dict(definition=value,head=updated)

    def listing(self,db,actor,workspace,purpose,kind,limit,cursor):
        items=[]
        for row in db.execute("SELECT h.id,h.body FROM policy_heads h JOIN objects o ON o.id=json_extract(h.body,'$.latest_definition_version.id') AND o.workspace=h.workspace WHERE h.workspace=? ORDER BY o.created DESC,h.id DESC",(workspace,)):
            head=json.loads(row['body'])
            if kind and head['kind']!=kind:continue
            value=self.read(db,workspace,row['id'])['definition']
            items.append(dict(policy_id=row['id'],name=value['name'],kind=head['kind'],head_version=head['version'],latest_definition_version=head['latest_definition_version'],active_definition_version=head['active_definition_version']))
        return self.store.page(db,actor,workspace,encode(dict(resource='business_policies',purpose=purpose,kind=kind,limit=limit)),items,dict(id=workspace,revision=1,sha256=digest(items)),limit,cursor)
