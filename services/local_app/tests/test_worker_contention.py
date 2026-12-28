"""A real concurrent SQLite writer must not terminate the worker daemon."""
import contextlib
import json
import sqlite3
import threading
import time
import unittest
from unittest.mock import patch
import test_tagging


class WorkerContentionTests(unittest.TestCase):
    def test_daemon_survives_a_real_busy_writer_then_completes_the_original_queued_job_once(self):
        fixture=test_tagging.TaggingTests(methodName='runTest');fixture.setUp();self.addCleanup(fixture.tearDown)
        source,_,_=fixture.source();rule=fixture.policy([test_tagging.tag('repeat',test_tagging.condition('orders','gte','2'))]);job=fixture.calculate([source],rule)
        worker=fixture.worker;connection=worker.store.connection;entered=threading.Event();failed=threading.Event();stopped=threading.Event();errors=[]
        @contextlib.contextmanager
        def brief_wait():
            with connection() as db:
                db.execute('PRAGMA busy_timeout=1')
                if threading.current_thread() is thread:entered.set()
                yield db
        def run():
            try:worker.run(stopped)
            except BaseException as error:errors.append(error);failed.set()
        holder=sqlite3.connect(worker.store.path,isolation_level=None);holder.execute('BEGIN IMMEDIATE');thread=threading.Thread(target=run)
        try:
            with patch.object(worker.store,'connection',brief_wait):
                thread.start();self.assertTrue(entered.wait(2));failed.wait(.05)
                self.assertTrue(thread.is_alive(),repr(errors));self.assertEqual(errors,[])
                holder.rollback();until=time.monotonic()+3;state=None
                while time.monotonic()<until:
                    with connection() as db:state=json.loads(db.execute('SELECT body FROM jobs WHERE id=?',(job['id'],)).fetchone()[0])
                    if state['state']=='succeeded':break
                    time.sleep(.02)
                self.assertEqual(state['state'],'succeeded');self.assertIsNotNone(state['output_version'])
                stopped.set();thread.join(2);self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
        finally:
            holder.rollback();holder.close();stopped.set()
            if thread.ident:thread.join(2)
        with connection() as db:
            body=json.loads(db.execute('SELECT body FROM jobs WHERE id=?',(job['id'],)).fetchone()[0]);self.assertEqual(body['revision'],3)

    def test_non_busy_sql_errors_are_not_silently_retried(self):
        fixture=test_tagging.TaggingTests(methodName='runTest');fixture.setUp();self.addCleanup(fixture.tearDown)
        def invalid_query():
            with fixture.app.state.store.connection() as db:db.execute('SELECT * FROM no_such_worker_table')
        with patch.object(fixture.worker,'run_once',side_effect=invalid_query):
            with self.assertRaisesRegex(sqlite3.OperationalError,'no such table'):fixture.worker.run(threading.Event())
