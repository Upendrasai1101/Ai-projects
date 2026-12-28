import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from accounts import Store


class B7Concurrency(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Store(str(Path(self.tmp.name)/'test.sqlite3'))

    def test_atomic_quota_reservation(self):
        self.assertTrue(self.db.consume('user','day',1))
        self.assertEqual(self.db.consume_many([('ip','day',10),('user','day',1)]),1)
        self.assertIsNone(self.db.one('SELECT count FROM usage WHERE owner=?',('ip',)))
        self.assertEqual(self.db.one('SELECT count FROM usage WHERE owner=?',('user',))['count'],1)

    def test_concurrent_quota_limit(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda _:self.db.consume_many([('ip','day',20),('user','day',5)]),range(24)))
        self.assertEqual(results.count(None),5)
        for owner in ('ip','user'):
            self.assertEqual(self.db.one('SELECT count FROM usage WHERE owner=?',(owner,))['count'],5)

    def test_concurrent_task_limit(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda i:self.db.create_task('owner',f'task {i}','','2026-12-28T10:00:00',limit=5),range(24)))
        ids=[value for value in results if value is not None]
        self.assertEqual(len(ids),5)
        self.assertEqual(len(set(ids)),5)
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM user_tasks')['n'],5)

    def test_concurrent_history_turns(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i:self.db.save_turn('owner','chat',f'q{i}',f'a{i}'),range(24)))
        rows=self.db.rows('SELECT seq,question,reply FROM turns WHERE owner=? AND conversation=? ORDER BY seq',('owner','chat'))
        self.assertEqual([r['seq'] for r in rows],list(range(1,25)))
        self.assertEqual({r['question'] for r in rows},{f'q{i}' for i in range(24)})
        self.assertTrue(all(r['reply'][1:]==r['question'][1:] for r in rows))

if __name__=='__main__': unittest.main()
