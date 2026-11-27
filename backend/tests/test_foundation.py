import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import timedelta
from app import create_app
from config import load_settings
from rules import now
from store import Store
from tests.fake_oracle import TestConnection

class FoundationTests(unittest.TestCase):
    def test_configuration_reload(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            path=Path(directory)/'.env'
            path.write_text('ORACLE_USER=first\nORACLE_PASSWORD="ends=with=equals"\n')
            self.assertEqual(load_settings(path)['ORACLE_PASSWORD'],'ends=with=equals')
            path.write_text('ORACLE_USER=second\n')
            self.assertEqual(load_settings(path)['ORACLE_USER'],'second')
            self.assertNotIn('ORACLE_USER',os.environ)
            os.environ['ORACLE_USER']='override'
            self.assertEqual(load_settings(path)['ORACLE_USER'],'override')

    def test_initializer_refuses_existing_schema(self):
        statements=[]
        class Cursor:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def execute(self,sql): statements.append(sql)
            def fetchone(self): return (1,)
        class Connection:
            def cursor(self): return Cursor()
            def close(self): pass
        app=create_app({'TESTING':True,'CONNECTION_FACTORY':Connection})
        result=app.test_cli_runner().invoke(args=['init-db'])
        self.assertNotEqual(result.exit_code,0)
        self.assertIn('empty dedicated schema',result.output)
        self.assertEqual(statements,['SELECT COUNT(*) FROM user_objects'])

class AuthenticationTests(unittest.TestCase):
    def test_password_reset_routes_are_absent(self):
        routes = {rule.rule for rule in self.app.url_map.iter_rules()}
        for path in ('forgot-password', 'reset-password'):
            self.assertNotIn('/api/auth/' + path, routes)

    def setUp(self):
        self.connection=TestConnection()
        self.db=Store(self.connection)
        self.app=create_app({'TESTING':True,'CONNECTION_FACTORY':lambda:self.connection})
        self.client=self.app.test_client()
        self.payload={'email':'phase2@example.com','password':'TestPassword123','full_name':'Phase Two','role':'Attendee'}
        response=self.client.post('/api/auth/register',json=self.payload)
        self.assertEqual(response.status_code,201)
        self.token=response.json['token']
        self.uid=response.json['user']['user_id']
        self.headers={'Authorization':'Bearer '+self.token}

    def tearDown(self): self.connection.raw.close()

    def test_hashing_and_private_responses(self):
        self.assertNotEqual(self.db.get('USERS',self.uid)['password_hash'],self.payload['password'])
        session=self.db.one('SELECT * FROM AUTH_SESSIONS WHERE user_id=:u',u=self.uid)
        self.assertEqual(session['token_hash'],hashlib.sha256(self.token.encode()).hexdigest())
        response=self.client.get('/api/screens/profile',headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertNotIn('password_hash',response.get_data(as_text=True))
        self.assertEqual(response.json['cards'][0], {
            'title': 'Registered email', 'subtitle': self.payload['email'],
        })

    def test_organizer_signup_explains_missing_or_oversized_organization_name(self):
        payload = {**self.payload, 'email':'new-organizer@example.com', 'role':'Organizer'}
        for name, expected in [('', 'Enter an organization name'), ('é'*101, 'Organization name must be at most 200 bytes')]:
            with self.subTest(name_length=len(name)):
                response = self.client.post('/api/auth/register',json={**payload,'organization_name':name})
                self.assertEqual(response.status_code,400)
                self.assertIn(expected,response.json['error'])
                self.assertIsNone(self.db.one('SELECT user_id FROM USERS WHERE email=:e',e=payload['email']))
        response = self.client.post('/api/auth/register',json={**payload,'organization_name':'  Example Events  '})
        self.assertEqual(response.status_code,201)
        uid = response.json['user']['user_id']
        self.assertEqual(self.db.get('ORGANIZERS',uid)['organization_name'],'Example Events')

    def test_admin_boundaries(self):
        response=self.client.post('/api/auth/register',json={**self.payload,'email':'evil@example.com','role':'Admin'})
        self.assertEqual(response.status_code,400)
        self.assertIsNone(self.db.one('SELECT * FROM USERS WHERE email=:e',e='evil@example.com'))
        self.db.insert('ADMINS',dict(admin_id=self.uid,admin_level='SUPER_ADMIN',created_at=now()))
        self.connection.commit()
        self.assertEqual(self.client.post('/api/auth/login',json=self.payload).status_code,403)
        self.assertEqual(self.client.post('/api/auth/login',json={**self.payload,'admin':'false'}).status_code,400)
        self.assertEqual(self.client.post('/api/auth/login',json={**self.payload,'admin':True}).status_code,200)

    def test_logout_and_expiry(self):
        self.assertEqual(self.client.post('/api/auth/logout').status_code, 401)
        self.assertEqual(self.client.post('/api/auth/logout',headers=self.headers).status_code,200)
        self.assertEqual(self.client.get('/api/screens/profile',headers=self.headers).status_code,401)
        response=self.client.post('/api/auth/login',json=self.payload)
        token=response.json['token']
        self.db.execute('UPDATE AUTH_SESSIONS SET expires_at=:n',n=now()-timedelta(seconds=1))
        self.connection.commit()
        self.assertEqual(self.client.get('/api/screens/profile',headers={'Authorization':'Bearer '+token}).status_code,401)

    def test_missing_lock(self):
        self.db.execute('DELETE FROM APP_LOCK')
        self.connection.commit()
        self.assertEqual(self.client.get('/api/screens/discover').status_code,503)

    def test_invalid_body_and_suspended_account(self):
        self.assertEqual(self.client.post('/api/auth/login',json=[]).status_code,400)
        self.db.update('USERS',self.uid,{'account_status':'SUSPENDED'})
        self.connection.commit()
        self.assertEqual(self.client.get('/api/screens/profile',headers=self.headers).status_code,401)
        self.assertEqual(self.client.post('/api/auth/login',json=self.payload).status_code,401)

    def test_password_change_revokes_session(self):
        response=self.client.post('/api/actions/password',headers=self.headers,json={'data':{'current':self.payload['password'],'password':'ChangedPassword123'}})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get('/api/screens/profile',headers=self.headers).status_code,401)
        self.assertEqual(self.client.post('/api/auth/login',json=self.payload).status_code,401)
        self.assertEqual(self.client.post('/api/auth/login',json={**self.payload,'password':'ChangedPassword123'}).status_code,200)

    def test_readiness_and_unknown_api(self):
        self.assertEqual(self.client.get('/api/ready').status_code,200)
        self.assertEqual(self.client.get('/api/unknown').status_code,404)
        self.db.execute('DELETE FROM APP_LOCK')
        self.connection.commit()
        self.assertEqual(self.client.get('/api/ready').status_code,503)
