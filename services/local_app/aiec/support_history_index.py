"""Transactional derived history index; original archives remain authoritative."""
import sqlite3
from .conditions import instant
from .store import Failure

METHOD = 'literal-casefold-absolute-time-trigram-v1'
MAX_CHARACTERS = 5_000_000


def time_key(value):
    seconds, fraction = instant(value)
    # A fixed-width ordinal second plus the exact fractional suffix sorts without
    # rounding to binary float or dropping sub-microsecond window boundaries.
    return f'{seconds:012d}' + format(fraction, 'f')[1:].rstrip('0')


class HistoryIndex:
    def __init__(self):
        self.fts = False

    def initialize(self, db):
        db.executescript('''
            CREATE TABLE IF NOT EXISTS support_history_index_heads(
                archive TEXT PRIMARY KEY,workspace TEXT NOT NULL,context_sha TEXT NOT NULL,
                method TEXT NOT NULL,row_count INTEGER NOT NULL,characters INTEGER NOT NULL,unknown_times INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS support_history_index_rows(
                id INTEGER PRIMARY KEY,archive TEXT NOT NULL,workspace TEXT NOT NULL,connection TEXT NOT NULL,
                message TEXT NOT NULL,time_key TEXT,folded_text TEXT NOT NULL,UNIQUE(archive,message));
            CREATE INDEX IF NOT EXISTS support_history_time_scope
                ON support_history_index_rows(workspace,connection,time_key,archive);
            CREATE INDEX IF NOT EXISTS support_history_archive_rows ON support_history_index_rows(archive);
        ''')
        try:
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS support_history_fts USING fts5(folded_text,content='support_history_index_rows',content_rowid='id',tokenize='trigram case_sensitive 1')")
            self.fts = True
        except sqlite3.OperationalError as error:
            if not any(v in str(error).lower() for v in ['no such module: fts5', 'no such tokenizer: trigram', 'error in tokenizer constructor']):
                raise
            # SQLite builds without this optional tokenizer keep exact literal
            # behavior through the time index; setup discloses the actual engine.
            self.fts = False

    def descriptor(self):
        return dict(method=self.method, engine='sqlite_fts5_trigram' if self.fts else 'sqlite_time_index_literal',
            maximum_indexed_characters=MAX_CHARACTERS, exact_fractional_time=True,
            short_keywords='time_index_then_literal_match', authoritative_source='fixed_archive_context')

    @property
    def method(self):
        return METHOD + ('/fts5' if self.fts else '/time-only')

    def valid(self, db, archive):
        head = db.execute('SELECT * FROM support_history_index_heads WHERE archive=? AND workspace=?',
            (archive['version']['id'], archive['workspace'])).fetchone()
        if not head or head['context_sha'] != archive['context_version']['sha256'] or head['method'] != self.method:
            return None
        count = db.execute('SELECT count(*) FROM support_history_index_rows WHERE archive=? AND workspace=?',
            (archive['version']['id'], archive['workspace'])).fetchone()[0]
        return head if count == head['row_count'] else None

    def write(self, db, workspace, archive, conversation):
        identifier = archive['version']['id']
        rows = []
        for message in conversation['messages']:
            try:
                stamp = time_key(message['occurred_at'])
            except (ValueError, TypeError):
                stamp = None
            rows.append((identifier, workspace, archive['connection_id'], message['id'], stamp, message['text'].casefold()))
        characters = sum(len(row[-1]) for row in rows)
        used = db.execute('SELECT coalesce(sum(characters),0) FROM support_history_index_heads WHERE workspace=? AND archive<>?',
            (workspace, identifier)).fetchone()[0]
        if used + characters > MAX_CHARACTERS:
            raise Failure(413, '本机归档索引超过500万字符上限，未截断原话或发布半份归档。')
        rebuilding = bool(db.execute('SELECT 1 FROM support_history_index_heads WHERE archive=?', (identifier,)).fetchone()
            or db.execute('SELECT 1 FROM support_history_index_rows WHERE archive=?', (identifier,)).fetchone())
        db.execute('DELETE FROM support_history_index_rows WHERE archive=?', (identifier,))
        for row in rows:
            cursor = db.execute('INSERT INTO support_history_index_rows(archive,workspace,connection,message,time_key,folded_text) VALUES(?,?,?,?,?,?)', row)
            if self.fts and not rebuilding:
                db.execute('INSERT INTO support_history_fts(rowid,folded_text) VALUES(?,?)', (cursor.lastrowid, row[-1]))
        if self.fts and rebuilding:
            db.execute("INSERT INTO support_history_fts(support_history_fts) VALUES('rebuild')")
        # This completion record is written after all rows and token postings in
        # the same command/query transaction. A failure rolls them back together.
        db.execute('INSERT OR REPLACE INTO support_history_index_heads VALUES(?,?,?,?,?,?,?)',
            (identifier, workspace, archive['context_version']['sha256'], self.method, len(rows), characters,
             sum(row[-2] is None for row in rows)))

    def ensure(self, db, workspace, archive, load):
        value = dict(archive, workspace=workspace)
        head = self.valid(db, value)
        if head is None:
            self.write(db, workspace, archive, load())
            head = self.valid(db, value)
        return head

    def matches(self, db, workspace, connections, start, end, keyword):
        connection_slots = ','.join('?' for _ in connections)
        params = [workspace, *connections, time_key(start), time_key(end)]
        query = ('SELECT DISTINCT r.archive FROM support_history_index_rows r '
            'WHERE r.workspace=? AND r.connection IN (' + connection_slots + ') AND r.time_key>=? AND r.time_key<?')
        if keyword:
            folded = keyword.casefold()
            if self.fts and len(folded) >= 3:
                query += ' AND r.id IN (SELECT rowid FROM support_history_fts WHERE support_history_fts MATCH ?)'
                params.append('"' + folded.replace('"', '""') + '"')
            query += ' AND instr(r.folded_text,?)>0'
            params.append(folded)
        return {row[0] for row in db.execute(query, params)}
