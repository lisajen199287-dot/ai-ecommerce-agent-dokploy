"""Current local test authority, organization membership and policy capabilities."""
import json
from .store import Failure

CAPABILITIES=('policy.read','policy.prepare','policy.review','policy.execute')


class PolicyAccess:
    def __init__(self,store):self.store=store

    def initialize(self):
        with self.store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS organization_members(actor TEXT,org TEXT,active INTEGER NOT NULL,
                    PRIMARY KEY(actor,org));
                CREATE TABLE IF NOT EXISTS policy_permissions(actor TEXT,workspace TEXT,capability TEXT,
                    active INTEGER NOT NULL,PRIMARY KEY(actor,workspace,capability));
                CREATE TABLE IF NOT EXISTS access_epochs(actor TEXT,workspace TEXT,revision INTEGER NOT NULL,
                    PRIMARY KEY(actor,workspace));
            ''')
            for table in ['members','organization_members','policy_permissions']:
                for event in ['INSERT','UPDATE','DELETE']:
                    row='OLD' if event=='DELETE' else 'NEW'
                    if table=='organization_members':
                        change=f"INSERT INTO access_epochs SELECT {row}.actor,w.id,1 FROM workspaces w WHERE w.org={row}.org ON CONFLICT(actor,workspace) DO UPDATE SET revision=revision+1;"
                    else:
                        change=f"INSERT INTO access_epochs VALUES({row}.actor,{row}.workspace,1) ON CONFLICT(actor,workspace) DO UPDATE SET revision=revision+1;"
                    db.executescript(f'CREATE TRIGGER IF NOT EXISTS access_epoch_{table}_{event.lower()} AFTER {event} ON {table} BEGIN {change} END;')
        # This is the server-created local fixture operator, not a Google/cloud identity.
        # No HTTP API assigns roles; reopening never reactivates revoked rows.
        with self.store.transaction() as db:
            if db.execute("SELECT 1 FROM settings WHERE key='local_policy_access_bootstrap_v1'").fetchone():return
            context=self.store.context(db)
            for w in context['workspaces']:
                db.execute('INSERT OR IGNORE INTO organization_members VALUES(?,?,1)',(context['actor'],w['org']))
                db.execute('INSERT OR IGNORE INTO access_epochs VALUES(?,?,1)',(context['actor'],w['id']))
                for capability in CAPABILITIES:
                    db.execute('INSERT OR IGNORE INTO policy_permissions VALUES(?,?,?,1)',(context['actor'],w['id'],capability))
            db.execute("INSERT INTO settings VALUES('local_policy_access_bootstrap_v1','server-created-local-test-operator-only')")

    def authority(self,db,workspace):
        rows=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='authority'",(workspace,)).fetchall()
        if len(rows)!=1:raise Failure(403,'本机测试用途依据未明确。','policy_unconfirmed')
        value=json.loads(rows[0][0])
        authorization='user-approved-local-application-20261030'
        if value.get('authorization')=='cangshan-sso-analysis-only':
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sso_spaces'").fetchone() or not db.execute("SELECT 1 FROM sso_spaces WHERE w=?",(workspace,)).fetchone():
                raise Failure(403,'未登记的企业或个人空间。','policy_unconfirmed')
            authorization='cangshan-sso-analysis-only'
        if any(value.get(k)!=v for k,v in dict(mode='local_test_data_only',purpose='analytics',persistent=True,authorization=authorization).items()):
            raise Failure(403,'当前配置没有本机规则测试启用依据。','policy_unconfirmed')
        return value['version']

    def guard(self,db,actor,workspace,capability):
        self.store.authorize(db,actor,workspace);authority=self.authority(db,workspace)
        if capability not in CAPABILITIES or not db.execute('SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability=? AND active=1',(actor,workspace,capability)).fetchone():
            raise Failure(403,'当前本机测试身份没有此规则操作能力。','forbidden')
        epoch=db.execute('SELECT revision FROM access_epochs WHERE actor=? AND workspace=?',(actor,workspace)).fetchone()
        if not epoch:raise Failure(403,'当前访问修订未核验。','forbidden')
        return dict(actor=actor,access_epoch=epoch[0],authority_version=authority)

    def setup(self,db,actor,workspace):
        self.store.authorize(db,actor,workspace);self.authority(db,workspace)
        allowed={r[0] for r in db.execute('SELECT capability FROM policy_permissions WHERE actor=? AND workspace=? AND active=1',(actor,workspace))}
        return dict(mode='local_test_only',actor_id=actor,capabilities={k:k in allowed for k in CAPABILITIES},
            explanation='能力来自本机服务端测试配置；真实组织角色、数据用途及生产执行另行核验。')
