import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from flask import jsonify
import app as main
from accounts import Store


class B7Security(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        db = Store(str(Path(self.tmp.name) / 'test.sqlite3'))
        cfg = patch.dict(main.app.config, {'PANDA_STORE': db, 'PANDA_GUEST_LIMIT': 2, 'PANDA_GUEST_IP_LIMIT': 100})
        cfg.start(); self.addCleanup(cfg.stop)
        self.a = main.app.test_client()
        self.b = main.app.test_client()

    def test_tasks_are_owner_scoped_and_ids_unique(self):
        first = self.a.post('/tasks', json={'task':'private reminder','remind_at':'2020-01-01T10:00'}).json['id']
        self.assertEqual(self.b.get('/tasks').json['tasks'], [])
        self.assertEqual(self.b.post(f'/tasks/{first}/done').status_code, 404)
        self.assertEqual(self.b.delete(f'/tasks/{first}').status_code, 404)
        self.assertEqual(len(self.a.get('/tasks/due').json['tasks']), 1)
        second = self.a.post('/tasks', json={'task':'second'}).json['id']
        self.assertNotEqual(first, second)
        self.assertEqual(self.a.delete(f'/tasks/{first}').status_code, 200)
        self.assertEqual(self.a.post('/account/register',json={'username':'task-owner','password':'test-password-123'}).status_code,201)
        self.assertEqual(self.a.get('/tasks').json['tasks'], [])

    def test_canvas_isolated_and_validated(self):
        buf = io.BytesIO(); Image.new('RGB',(3,3)).save(buf,format='PNG')
        png = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
        self.assertEqual(self.a.post('/canvas/save', json={'image':png}).status_code,200)
        self.assertEqual(self.a.get('/canvas/load').json['image'],png)
        self.assertIsNone(self.b.get('/canvas/load').json['image'])
        self.assertEqual(self.b.post('/canvas/save',json={'image':'invalid'}).status_code,400)

    def test_secondary_limits_and_security_headers(self):
        with patch.object(main.app,'view_functions',dict(main.app.view_functions)):
            main.app.view_functions['discover_media_route' if 'discover_media_route' in main.app.view_functions else next(r.endpoint for r in main.app.url_map.iter_rules() if r.rule=='/discover-media')]=lambda:jsonify(ok=True)
            for _ in range(2):
                self.assertEqual(self.a.post('/discover-media',json={}).status_code,200)
            self.assertEqual(self.a.post('/discover-media',json={}).status_code,429)
        response=self.a.get('/tasks')
        self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertEqual(self.a.post('/tasks',json={'task':'test'},headers={'Origin':'https://example.invalid'}).status_code,403)
        self.assertEqual(self.a.get('/account/status').json['used'],0)

    def test_guest_ip_resource_cap(self):
        with patch.dict(main.app.config,{'PANDA_GUEST_IP_LIMIT':1}):
            endpoint=next(r.endpoint for r in main.app.url_map.iter_rules() if r.rule=='/discover-media')
            with patch.dict(main.app.view_functions,{endpoint:lambda:jsonify(ok=True)}):
                self.assertEqual(self.a.post('/discover-media',json={}).status_code,200)
                self.assertEqual(self.b.post('/discover-media',json={}).status_code,429)

class GuestOnlySecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Store(str(Path(self.tmp.name) / 'panda_guest.sqlite3'), guest_only=True)
        cfg = patch.dict(main.app.config, {'PANDA_STORE': self.db, 'PANDA_GUEST_ONLY': True,
                         'PANDA_GUEST_LIMIT': 2, 'PANDA_GUEST_IP_LIMIT': 100,
                         'SESSION_COOKIE_SECURE': True})
        cfg.start(); self.addCleanup(cfg.stop)
        self.a, self.b = main.app.test_client(), main.app.test_client()

    def test_blocked_routes_and_no_provider_fallback(self):
        with patch('requests.sessions.Session.request', side_effect=AssertionError('Unexpected network request')) as network:
            for route in ['/account/register','/account/login','/profile','/memory/clear',
                          '/upload','/discover-media','/generate-media','/mail/generate',
                          '/study/ask','/study/summarize','/orator/generate','/maps/resolve',
                          '/charts/render','/canvas/save','/pad/save','/tasks','/account/feedback']:
                self.assertEqual(self.a.post(route,json={}).status_code,403,route)
            for route in ['/weather','/news','/memory','/profile','/admin/overview',
                          '/account/conversations','/canvas/load','/pad/load']:
                self.assertEqual(self.a.get(route).status_code,403,route)
            self.assertEqual(self.a.post('/chat',json={'message':'What is photosynthesis?'}).status_code,503)
            self.assertEqual(self.a.post('/chat',json={'message':'Current news','search_mode':'live'}).status_code,503)
            network.assert_not_called()
        self.assertEqual({r['name'] for r in self.db.rows("SELECT name FROM sqlite_master WHERE type='table'")},{'usage'})

    def test_guest_isolation_quota_and_legacy_cookie(self):
        with self.a.session_transaction() as s:
            s['account_token']='synthetic-old-token';s['profile']='synthetic-data'
        first=self.a.get('/account/status')
        self.assertTrue(first.json['guest_only']);self.assertIsNone(first.json['user'])
        cookie=first.headers.get('Set-Cookie','')
        self.assertIn('Secure',cookie);self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=Lax',cookie)
        with self.a.session_transaction() as s:
            self.assertEqual(set(s),{'guest_only_issued','uid'});uid=s['uid']
        self.b.get('/account/status')
        with self.b.session_transaction() as s: self.assertNotEqual(uid,s['uid'])
        for _ in range(2): self.assertEqual(self.a.post('/chat',json={'message':'Unanswered question'}).status_code,503)
        self.assertEqual(self.a.post('/chat',json={'message':'Another question'}).status_code,429)
        self.assertEqual(self.b.get('/account/status').json['used'],0)
        self.assertEqual(self.a.get('/account/status').json['used'],2)

    def test_retention_and_no_private_database_reuse(self):
        self.db.write('INSERT INTO usage(owner,day,count) VALUES(?,?,?)',('synthetic-old-guest','2000-01-01',1))
        with self.a.session_transaction() as s: s['uid']='00000000-0000-0000-0000-000000000001';s['guest_only_issued']=1
        self.a.get('/account/status')
        self.assertFalse(self.db.rows('SELECT * FROM usage WHERE day=?',('2000-01-01',)))
        with self.a.session_transaction() as s:self.assertNotEqual(s['uid'],'00000000-0000-0000-0000-000000000001')
        path=str(Path(self.tmp.name)/'original.sqlite3');original=Store(path)
        original.write('INSERT INTO accounts(id,username,password_hash) VALUES(?,?,?)',('fixture','synthetic','test-hash'))
        with self.assertRaises(RuntimeError): Store(path,guest_only=True)
        self.assertEqual(original.one('SELECT username FROM accounts WHERE id=?',('fixture',))['username'],'synthetic')

    def test_notice_headers_local_data_and_cross_origin(self):
        response=self.a.get('/')
        self.assertIn(b'panda-guest-only',response.data);self.assertIn(b'temporary session data',response.data)
        self.assertNotIn(b'https://cdn.jsdelivr.net',response.data)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertIn("connect-src 'self'",response.headers['Content-Security-Policy'])
        self.assertIn('geolocation=()',response.headers['Permissions-Policy'])
        self.assertEqual(self.a.post('/chat',json={'message':'test'},headers={'Origin':'https://invalid.example'}).status_code,403)
        result=self.a.post('/chat',json={'message':'Chart: Apples: 10, Bananas: 20','visual':'chart'})
        self.assertEqual(result.status_code,200);self.assertEqual(result.json['widget_type'],'chart')
        self.assertFalse(result.json['searched']);self.assertNotIn('feedback_token', result.json)
        self.assertEqual(self.a.get('/health').json['external_integrations'],False)
        self.assertEqual(self.a.get('/health?private=synthetic').status_code,400)
        self.assertEqual(self.a.post('/chat',data='x'*33000,content_type='application/json').status_code,413)

    def test_normal_mode_stays_optional(self):
        normal=Store(str(Path(self.tmp.name)/'normal.sqlite3'))
        with patch.dict(main.app.config,{'PANDA_STORE':normal,'PANDA_GUEST_ONLY':False}):
            with self.b.get('/') as page:
                self.assertNotIn(b'name="panda-guest-only" content="1"',page.data)
            self.assertEqual(self.b.post('/account/register',json={'username':'fixture','password':'synthetic-password-123'}).status_code,201)
            self.assertEqual(self.b.get('/account/status').json['user']['username'],'fixture')


if __name__ == '__main__': unittest.main()
