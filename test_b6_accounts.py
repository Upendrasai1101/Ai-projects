import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from flask import jsonify
import app as main
from accounts import Store
from werkzeug.security import generate_password_hash

class B6Accounts(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/'test.sqlite3')
        self.db=Store(self.path)
        p=patch.dict(main.app.config,{'PANDA_STORE':self.db,'PANDA_GUEST_LIMIT':2,'PANDA_USER_LIMIT':3})
        p.start(); self.addCleanup(p.stop)
        self.a=main.app.test_client(); self.b=main.app.test_client()
    def register(self,client,name='tester'):
        return client.post('/account/register',json={'username':name,'password':'twelve-char-test-password'})
    def chat(self,client,cid='shared',message='sample question'):
        with patch.object(main,'live_search',side_effect=lambda *a:jsonify(reply='mocked answer',session_id=cid)):
            return client.post('/chat',json={'message':message,'search_mode':'live','session_id':cid})
    def test_auth_and_revocation(self):
        self.assertEqual(self.register(self.a).status_code,201)
        row=self.db.one('SELECT password_hash FROM accounts WHERE username=?',('tester',))
        self.assertNotIn('twelve-char-test-password',row['password_hash'])
        self.assertEqual(self.register(self.b).status_code,409)
        self.assertEqual(self.b.post('/account/login',json={'username':'tester','password':'wrong'}).status_code,401)
        self.assertEqual(self.b.post('/account/login',json={'username':'tester','password':'twelve-char-test-password'}).status_code,200)
        with self.a.session_transaction() as s: token=s['account_token']
        self.a.post('/account/logout',json={})
        with self.a.session_transaction() as s: s['account_token']=token
        self.assertIsNone(self.a.get('/account/status').json['user'])
        self.assertIsNotNone(self.b.get('/account/status').json['user'])
    def test_refresh_cookie_and_private_status(self):
        response=self.register(self.a,'refreshuser')
        self.assertEqual(response.status_code,201)
        self.assertIn('Expires=',response.headers['Set-Cookie'])
        self.assertIn('HttpOnly',response.headers['Set-Cookie'])
        for _ in range(3):
            r=self.a.get('/account/status')
            self.assertEqual(r.json['user']['username'],'refreshuser')
            self.assertIn('no-store',r.headers['Cache-Control'])
            self.assertFalse(r.json['persistent_accounts'])
        self.a.post('/account/logout',json={})
        self.assertIsNone(self.a.get('/account/status').json['user'])

    def test_verified_shared_ip_question_cap(self):
        with patch.dict(main.app.config,{'PANDA_VERIFIED_CLIENT_IP':True,
                                        'PANDA_GUEST_LIMIT':10,
                                        'PANDA_GUEST_IP_QUESTION_LIMIT':50}):
            with patch.object(main,'live_search',side_effect=lambda *a:jsonify(reply='synthetic answer',session_id='synthetic')):
                for i in range(5):
                    client=main.app.test_client()
                    for j in range(10):
                        r=client.post('/chat',json={'message':'example','search_mode':'live'},
                            environ_overrides={'REMOTE_ADDR':'192.0.2.10'},
                            headers={'X-Forwarded-For':f'198.51.100.{j+1}'})
                        self.assertEqual(r.status_code,200)
                new=main.app.test_client()
                r=new.post('/chat',json={'message':'example','search_mode':'live'},
                    environ_overrides={'REMOTE_ADDR':'192.0.2.10'})
                self.assertEqual(r.status_code,429)
                self.assertEqual(new.get('/account/status').json['used'],0)
                self.assertEqual(new.post('/chat',json={'message':'example','search_mode':'live'},
                    environ_overrides={'REMOTE_ADDR':'192.0.2.11'}).status_code,200)

    def test_quota_guest_and_account(self):
        self.assertEqual(self.chat(self.a).status_code,200)
        self.assertEqual(self.chat(self.a).status_code,200)
        self.assertEqual(self.chat(self.a).status_code,429)
        self.assertEqual(self.a.get('/account/status').json['used'],2)
        self.assertEqual(self.register(self.a).status_code,201)
        for _ in range(3): self.assertEqual(self.chat(self.a).status_code,200)
        self.assertEqual(self.chat(self.a).status_code,429)
        self.a.post('/account/logout',json={})
        self.assertEqual(self.chat(self.a).status_code,429)
    def test_persistence_and_owner_isolation(self):
        self.register(self.a,'alice'); self.register(self.b,'bob')
        self.chat(self.a,message='alice private'); self.chat(self.b,message='bob private')
        self.assertNotIn('bob private',str(self.a.get('/account/conversations/shared').json))
        self.assertNotIn('alice private',str(self.b.get('/account/conversations/shared').json))
        self.assertEqual(self.a.patch('/account/conversations/shared',json={'title':'renamed'}).status_code,200)
        self.assertEqual(self.a.get('/account/conversations?q=renamed').json['conversations'][0]['title'],'renamed')
        self.assertEqual(self.a.delete('/account/conversations/shared').status_code,200)
        self.assertEqual(self.a.get('/account/conversations/shared').status_code,404)
        uid=self.b.get('/account/status').json['user']['id']
        self.assertEqual(Store(self.path).history(uid,'shared')[0]['content'],'bob private')
    def test_memory_opt_in_and_clear(self):
        self.register(self.a); self.register(self.b,'other')
        self.assertFalse(self.a.get('/account/status').json['user']['memory_enabled'])
        self.a.post('/account/memory',json={'enabled':True})
        self.a.post('/profile',json={'name':'Alice'})
        self.assertEqual(self.a.get('/memory').json['memory'],{'name':'Alice'})
        self.assertEqual(self.b.get('/memory').json['memory'],{})
        self.a.post('/memory/clear',json={})
        self.assertEqual(self.a.get('/memory').json['memory'],{})
    def test_password_minimum_consistent(self):
        self.assertEqual(self.a.get('/account/status').json['password_min'],15)
        self.assertEqual(self.a.post('/account/register',json={'username':'policy','password':'A'*14}).status_code,400)
        self.assertEqual(self.a.post('/account/register',json={'username':'policy','password':'A'*15}).status_code,201)
        with patch.dict(main.app.config,{'PANDA_PASSWORD_MIN':8}):
            self.assertEqual(self.b.get('/account/status').json['password_min'],15)
            self.assertEqual(self.b.post('/account/register',json={'username':'short','password':'A'*14}).status_code,400)

    def test_legacy_short_password_login(self):
        legacy_password='old-pass'
        legacy_hash=generate_password_hash(legacy_password)
        self.assertTrue(self.db.write('INSERT INTO accounts(id,username,password_hash) VALUES(?,?,?)',('synthetic-legacy-id','legacy-fixture',legacy_hash)))
        self.assertEqual(self.a.post('/account/login',json={'username':'legacy-fixture','password':legacy_password}).status_code,200)
        self.assertEqual(self.a.get('/account/status').json['password_min'],15)
        self.assertEqual(self.a.get('/account/status').json['user']['username'],'legacy-fixture')
        stored=self.db.one('SELECT password_hash FROM accounts WHERE id=?',('synthetic-legacy-id',))
        self.assertEqual(stored['password_hash'],legacy_hash)

    def test_cross_origin_and_guest_access(self):
        self.assertEqual(self.a.get('/account/conversations').status_code,401)
        self.assertEqual(self.a.post('/account/register',json={},headers={'Origin':'https://example.invalid'}).status_code,403)
        self.assertEqual(self.a.post('/account/register',json={'username':'bad','password':'short'}).status_code,400)

if __name__=='__main__': unittest.main()
