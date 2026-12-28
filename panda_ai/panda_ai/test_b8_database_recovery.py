import tempfile
import unittest
from pathlib import Path
from flask import Flask, jsonify, request
from accounts import Store, init_accounts


class B8LocalDatabaseRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/'restart-test.sqlite3')
        self.secret='synthetic-restart-test-key-not-for-production'

    def new_application(self):
        app=Flask(__name__)
        app.config.update(TESTING=True, SECRET_KEY=self.secret, PANDA_GUEST_LIMIT=10, PANDA_USER_LIMIT=30, PANDA_ADMIN_LIMIT=100)
        db=Store(self.path)
        init_accounts(app,db)
        @app.post('/chat')
        def mock_chat():
            return jsonify(reply='Offline test response',session_id=request.json.get('session_id'))
        return app,db

    def test_restart_persists_auth_history_limits_and_roles(self):
        app1,db1=self.new_application(); client1=app1.test_client()
        self.assertEqual(client1.post('/account/register',json={'username':'restart-test','password':'synthetic-password-123'}).status_code,201)
        user=client1.get('/account/status').json['user']; owner=user['id']
        self.assertEqual(client1.post('/chat',json={'message':'Offline question','session_id':'restart-chat'}).status_code,200)
        db1.write("INSERT INTO account_access(account_id,role,enabled) VALUES(?,'admin',1)",(owner,))
        task=db1.create_task('user:'+owner,'Offline reminder','','2026-12-28T00:00:00')
        db1.save_profile(owner,{'name':'Synthetic profile'})
        with client1.session_transaction() as session1: synthetic_session=dict(session1)
        # Recreate both Flask and Store, keeping only synthetic persisted state.
        app2,db2=self.new_application(); client2=app2.test_client()
        with client2.session_transaction() as session2: session2.update(synthetic_session)
        status=client2.get('/account/status').json
        self.assertEqual(status['user']['id'],owner)
        self.assertEqual(status['user']['role'],'admin')
        self.assertEqual((status['used'],status['limit']),(1,100))
        self.assertEqual(client2.get('/account/conversations/restart-chat').json['messages'][0]['content'],'Offline question')
        self.assertEqual(db2.profile(owner),{'name':'Synthetic profile'})
        self.assertEqual(db2.one('SELECT task FROM user_tasks WHERE owner=? AND id=?',('user:'+owner,task))['task'],'Offline reminder')
        self.assertEqual(app2.test_client().get('/account/conversations/restart-chat').status_code,401)
        self.assertEqual(client2.post('/account/logout',json={}).status_code,200)
        with client2.session_transaction() as session2: session2.update(synthetic_session)
        self.assertIsNone(client2.get('/account/status').json['user'])

if __name__=='__main__': unittest.main()
