import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from flask import jsonify
import app as main
from accounts import Store, track_http
from admin_access import grant_admin

class B6Admin(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=Store(str(Path(tmp.name)/'test.sqlite3'))
        ctx=patch.dict(main.app.config,{'PANDA_STORE':self.db,'PANDA_GUEST_LIMIT':10,'PANDA_USER_LIMIT':30});ctx.start();self.addCleanup(ctx.stop)
        self.admin=main.app.test_client();self.user=main.app.test_client();self.guest=main.app.test_client()
        for client,name in [(self.admin,'operator'),(self.user,'person')]:
            self.assertEqual(client.post('/account/register',json={'username':name,'password':'synthetic-test-password'}).status_code,201)
        grant_admin(self.db,'operator')
    def test_admin_quota_and_dashboard_access(self):
        self.assertEqual(self.admin.get('/account/status').json['limit'],100)
        self.assertEqual(self.user.get('/account/status').json['limit'],30)
        self.assertEqual(self.guest.get('/account/status').json['limit'],10)
        with patch.dict(main.app.config,{'PANDA_ADMIN_LIMIT':2}):
            for _ in range(2):
                self.assertEqual(self.admin.post('/chat',json={'message':'Bar chart: A: 5, B: 8','session_id':'quota-test'}).status_code,200)
            self.assertEqual(self.admin.post('/chat',json={'message':'Bar chart: A: 5, B: 8','session_id':'quota-test'}).status_code,429)
            self.assertEqual(self.admin.get('/admin/overview').status_code,200)
            self.assertEqual(self.admin.get('/account/status').json['used'],2)

    def test_permissions_and_disable(self):
        self.assertEqual(self.user.get('/admin/overview').status_code,403)
        self.assertEqual(self.guest.get('/admin/overview').status_code,403)
        detail=self.admin.get('/admin/overview').json
        self.assertEqual(detail['total_users'],2)
        self.assertNotIn('password',str(detail))
        own=self.admin.get('/account/status').json['user']['id']
        uid=self.user.get('/account/status').json['user']['id']
        self.assertEqual(self.user.patch('/admin/users/'+uid,json={'enabled':False}).status_code,403)
        self.assertEqual(self.admin.patch('/admin/users/'+own,json={'enabled':False}).status_code,403)
        self.assertEqual(self.admin.patch('/admin/users/'+uid,json={'enabled':False}).status_code,200)
        self.assertIsNone(self.user.get('/account/status').json['user'])
        self.assertEqual(self.user.post('/account/login',json={'username':'person','password':'synthetic-test-password'}).status_code,401)
        self.assertEqual(self.admin.patch('/admin/users/'+uid,json={'enabled':True}).status_code,200)
        self.assertEqual(self.user.post('/account/login',json={'username':'person','password':'synthetic-test-password'}).status_code,200)
        self.assertEqual(len(self.db.rows('SELECT action FROM admin_audit')),3)
    def test_telemetry_outcomes_and_feedback(self):
        with main.app.test_request_context('/'):
            track_http('Groq','chat',Mock(return_value=Mock(status_code=200)),slot='key-1')
            track_http('Groq','chat',Mock(return_value=Mock(status_code=429)),slot='key-1')
            with self.assertRaises(TimeoutError):track_http('Groq','chat',Mock(side_effect=TimeoutError),slot='key-1')
        d=self.admin.get('/admin/overview').json['providers'][0]
        self.assertEqual((d['daily'],d['monthly'],d['success'],d['failure']),(3,3,1,2))
        response=self.user.post('/chat',json={'message':'Bar chart: Apples: 5, Oranges: 8, Bananas: 3','session_id':'chart-test'})
        self.assertEqual(response.status_code,200);token=response.json['feedback_token']
        self.assertEqual(self.guest.post('/account/feedback',json={'token':token,'rating':'helpful'}).status_code,403)
        self.assertEqual(self.user.post('/account/feedback',json={'token':token+'x','rating':'helpful'}).status_code,400)
        self.assertEqual(self.user.post('/account/feedback',json={'token':token,'rating':'helpful'}).status_code,200)
        self.assertEqual(self.user.post('/account/feedback',json={'token':token,'rating':'not_helpful'}).status_code,200)
        self.assertEqual(self.admin.get('/admin/overview').json['feedback'],[{'rating':'not_helpful','total':1}])
    def test_widget_history_and_privacy(self):
        r=self.user.post('/chat',json={'message':'Bar chart: Apples: 5, Oranges: 8, Bananas: 3','session_id':'chart-test'})
        self.assertEqual(r.status_code,200)
        item=self.user.get('/account/conversations/chart-test').json['messages'][-1]
        self.assertEqual(item['widget_data']['labels'],['Apples','Oranges','Bananas'])
        uid=self.user.get('/account/status').json['user']['id']
        self.assertNotIn('widget_data',self.db.history(uid,'chart-test')[-1])
        self.assertEqual(self.admin.get('/account/conversations/chart-test').status_code,404)
        self.assertNotIn('Apples',str(self.admin.get('/admin/overview').json))
    def test_resolved_map_metadata(self):
        uid=self.user.get('/account/status').json['user']['id']; self.db.save_turn(uid,'map-test','Map question','Map answer',{'widget_type':'map','feedback_token':'synthetic','widget_data':None})
        self.db.update_widget(uid,'map-test','wrong','map',{'lat':1,'lon':2});self.assertIsNone(self.db.history(uid,'map-test',details=True)[-1]['widget_data'])
        self.db.update_widget(uid,'map-test','synthetic','map',{'lat':1,'lon':2,'zoom':8,'label':'Sample'});self.assertEqual(self.db.history(uid,'map-test',details=True)[-1]['widget_data']['lat'],1)

if __name__=='__main__':unittest.main()
