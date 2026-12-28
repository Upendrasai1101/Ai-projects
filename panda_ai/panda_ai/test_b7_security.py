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

if __name__ == '__main__': unittest.main()
