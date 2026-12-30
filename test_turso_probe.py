"""Synthetic transport tests; does not contact Turso or any provider."""
import os, tempfile, sqlite3, secrets, uuid, unittest
from pathlib import Path
from unittest.mock import patch
import requests
from turso_store import _arg, _decode, Connection, RemoteDatabaseError
from accounts import Store
from admin_access import grant_admin
class SyntheticEndpoint:
    def __init__(self, path):
        self.path=path; self.streams={}; self.requests=0
    def post(self, _session, url, *, json, timeout, allow_redirects):
        assert url=='https://synthetic.turso.io/v2/pipeline' and not allow_redirects
        self.requests+=1
        baton=json['baton']
        if baton is None: c=sqlite3.connect(self.path,isolation_level=None)
        else: c=self.streams.pop(baton)
        answers=[]
        closed=False
        for item in json['requests']:
            typ=item['type']
            try:
                if typ=='close':
                    c.close(); closed=True; result={'type':'close'}
                elif typ=='sequence':
                    c.executescript(item['sql']); result={'type':'sequence'}
                else:
                    stmt=item['stmt']; cur=c.execute(stmt['sql'], [_decode(v) for v in stmt['args']])
                    cols=[{'name':x[0]} for x in cur.description] if cur.description else []
                    rows=[[_arg(v) for v in r] for r in cur.fetchall()]
                    result={'type':'execute','result':{'cols':cols,'rows':rows,'affected_row_count':max(0,cur.rowcount)}}
                answers.append({'type':'ok','response':result})
            except sqlite3.Error:
                answers.append({'type':'error','error':{'message':'synthetic constraint failure'}})
        # Observed real Turso behavior: idle pipelines and ended transactions
        # have no baton, while open transactions retain their stream.
        if not closed and c.in_transaction:
            baton=uuid.uuid4().hex; self.streams[baton]=c
        else:
            if not closed: c.close()
            baton=None
        class Response:
            status_code=200
            def json(self): return {'baton':baton,'base_url':None,'results':answers}
        return Response()
class RemoteStoreProbe(unittest.TestCase):
    def test_transactional_store(self):
        with tempfile.TemporaryDirectory() as td:
            path=str(Path(td)/'mock.sqlite3')
            mock=SyntheticEndpoint(path)
            with patch.object(requests.Session,'post',autospec=True,side_effect=mock.post):
                db=Store('https://synthetic.turso.io',turso_token='synthetic-probe-only')
                db.write('INSERT INTO accounts(id,username,password_hash) VALUES(?,?,?)',('u1','synthetic_user','fake_hash'))
                db.write('INSERT INTO accounts(id,username,password_hash) VALUES(?,?,?)',('u2','synthetic_other','fake_hash'))
                grant_admin(db,'synthetic_user')
                db.save_turn('u1','c1','question','reply',{'searched':True})
                db.save_profile('u1',{'name':'Synthetic'})
                db.create_task('user:u1','Task','','now')
                db.write('INSERT INTO pad_notes(account_id,notes) VALUES(?,?)',('u1','Synthetic note'))
                self.assertIsNone(db.consume_many([('a','day',2),('b','day',1)]))
                self.assertEqual(db.consume_many([('a','day',2),('b','day',1)]),1)
                self.assertEqual(db.one('SELECT count FROM usage WHERE owner=?',('a',))['count'],1)
                db2=Store('https://synthetic.turso.io',turso_token='synthetic-probe-only')
                self.assertEqual(db2.one('SELECT role FROM account_access WHERE account_id=?',('u1',))['role'],'admin')
                self.assertEqual(db2.history('u1','c1')[1]['content'],'reply')
                self.assertEqual(db2.history('u2','c1'),[])
                self.assertEqual(db2.profile('u1')['name'],'Synthetic')
                self.assertEqual(db2.one('SELECT task FROM user_tasks WHERE owner=?',('user:u1',))['task'],'Task')
                self.assertEqual(db2.one('SELECT notes FROM pad_notes WHERE account_id=?',('u1',))['notes'],'Synthetic note')
                self.assertIsNone(db2.one('SELECT notes FROM pad_notes WHERE account_id=?',('u2',)))
                self.assertEqual(db2.one('SELECT count FROM usage WHERE owner=?',('a',))['count'],1)
                db2.write('DELETE FROM accounts WHERE id=?',('u1',))
                self.assertIsNone(db2.one('SELECT notes FROM pad_notes WHERE account_id=?',('u1',)))
                self.assertEqual(mock.streams,{})
    def test_closed_transaction_fails_without_reopening(self):
        class Response:
            status_code=200
            def json(self): return {'baton':None,'base_url':None,'results':[{'type':'ok','response':{'type':'execute','result':{'cols':[],'rows':[],'affected_row_count':0}}}]}
        c=Connection('https://synthetic.turso.io','synthetic')
        c.transaction=True; c.baton='old-baton'
        with patch.object(c.http,'post',return_value=Response()) as post:
            with self.assertRaisesRegex(RemoteDatabaseError,'transaction stream ended'):
                c.execute('SELECT 1')
            with self.assertRaisesRegex(RemoteDatabaseError,'stream unavailable'):
                c.execute('SELECT 1')
            self.assertEqual(post.call_count,1)
        c.close()
    def test_external_host_refused(self):
        for value in ('http://synthetic.turso.io','https://not-turso.io','https://synthetic.turso.io:8080','https://synthetic.turso.io@other.invalid'):
            with self.assertRaises(RemoteDatabaseError): Connection(value,'synthetic')
if __name__=='__main__': unittest.main(verbosity=2)
