"""A bundled starter library and explicit, versioned workspace review selection."""
import json
from pathlib import Path
from .policies import Policies
from .store import Failure, digest, encode, now

LIBRARY = Path(__file__).resolve().parents[1] / 'fixtures/builtin-review-dictionary-v1.json'


class ReviewLibrary:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts
        self.policies = Policies(store, contracts)

    @staticmethod
    def key(workspace):
        return 'automatic_copy_dictionary:' + workspace

    def initialize(self):
        library = json.loads(LIBRARY.read_text())
        with self.store.transaction() as db:
            context = self.store.context(db)
            for workspace in context['workspaces']:
                w = workspace['id']
                builtin_key = 'builtin_copy_dictionary_v1:' + w
                saved = db.execute('SELECT value FROM settings WHERE key=?', (builtin_key,)).fetchone()
                if saved:
                    # Never replace an operator choice or restore revoked objects on restart.
                    builtin = json.loads(saved[0])
                else:
                    value = self.policies.create(db, context['actor'], w, dict(
                        name=library['name'], purpose='analytics',
                        definition=dict(kind='review_dictionary', entries=library['entries'])))
                    metadata = self.store.put(db, w, 'copy_review_library', dict(
                        library=library, library_sha256=digest(library),
                        dictionary_version=value['definition']['version'], created_at=now()))
                    builtin = dict(metadata_version=metadata['version'], dictionary_version=value['definition']['version'])
                    db.execute('INSERT INTO settings VALUES(?,?)', (builtin_key, encode(builtin)))
                if not db.execute('SELECT 1 FROM settings WHERE key=?', (self.key(w),)).fetchone():
                    db.execute('INSERT INTO settings VALUES(?,?)', (self.key(w), encode(dict(
                        revision=1, dictionary_version=builtin['dictionary_version'], changed_at=now(),
                        changed_by='application_bootstrap'))))

    def current(self, db, workspace):
        row = db.execute('SELECT value FROM settings WHERE key=?', (self.key(workspace),)).fetchone()
        if not row:
            raise Failure(503, '自动检查词库尚未初始化。', 'capability_unverified')
        selection = json.loads(row[0])
        if type(selection.get('revision')) is not int or selection['revision'] < 1:
            raise Failure(409, '自动词库配置损坏，请恢复配置。', 'version_conflict')
        dictionary = self.policies.fixed(db, workspace, selection['dictionary_version']['id'])
        value = dictionary['definition']
        if value['version'] != selection['dictionary_version'] or value['definition']['kind'] != 'review_dictionary':
            raise Failure(409, '自动词库引用与固定版本不同。', 'version_conflict')
        if digest({k:v for k,v in value.items() if k!='version'}) != value['version']['sha256']:
            raise Failure(409, '自动词库内容摘要不符。', 'version_conflict')
        return selection, dictionary

    def setup(self, db, workspace):
        selection, dictionary = self.current(db, workspace)
        builtin = json.loads(db.execute('SELECT value FROM settings WHERE key=?', ('builtin_copy_dictionary_v1:'+workspace,)).fetchone()[0])
        metadata, _ = self.store.object(db, workspace, builtin['metadata_version']['id'], 'copy_review_library', builtin['metadata_version'])
        if digest({k:v for k,v in metadata.items() if k!='version'}) != metadata['version']['sha256'] or digest(metadata['library']) != metadata['library_sha256']:
            raise Failure(409, '内置词库来源记录摘要不符。', 'version_conflict')
        return dict(selection=selection, dictionary=dictionary, builtin=metadata,
                    automatic_on=['model_generation','operator_edit'], review_required=True)

    def select(self, db, actor, workspace, payload):
        if not isinstance(payload,dict) or set(payload) != {'expected_revision','dictionary_version'} or type(payload['expected_revision']) is not int:
            raise Failure(422, '切换词库需要当前修订和固定dictionary_version。')
        self.contracts.definition('common.schema.json', 'VersionRef', payload['dictionary_version'])
        old, _ = self.current(db, workspace)
        if old['revision'] != payload['expected_revision']:
            raise Failure(409, '自动检查词库已改变，请刷新后核对。', 'version_conflict')
        value = self.policies.fixed(db, workspace, payload['dictionary_version']['id'])['definition']
        if value['version'] != payload['dictionary_version'] or value['definition']['kind'] != 'review_dictionary':
            raise Failure(422, '需要可访问的固定违禁词库版本。')
        from .selling_points import SellingPoints
        SellingPoints(self.store, self.contracts).lineage(db, workspace, [value['version']])
        if digest({k:v for k,v in value.items() if k!='version'}) != value['version']['sha256']:
            raise Failure(409, '所选词库摘要不符。', 'version_conflict')
        new = dict(revision=old['revision']+1, dictionary_version=value['version'], changed_at=now(), changed_by=actor)
        db.execute('UPDATE settings SET value=? WHERE key=?', (encode(new), self.key(workspace)))
        return self.setup(db, workspace)
