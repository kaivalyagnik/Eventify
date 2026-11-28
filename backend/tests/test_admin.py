import unittest
from datetime import timedelta
import tests.test_system as fixtures
from rules import now
from screens import fmt


class AdminTests(unittest.TestCase):
    setUp=fixtures.ApiTest.setUp
    register=fixtures.ApiTest.register
    action=fixtures.ApiTest.action

    def tearDown(self): self.connection.raw.close()

    def screen(self,name,ident=None,token=None):
        return self.client.get('/api/screens/'+name,query_string={'id':ident} if ident else {},headers={'Authorization':'Bearer '+(token or self.admin_token)})

    def test_every_admin_screen_and_action_requires_admin(self):
        for name in ['admin','admin-users','admin-organizers','admin-events','admin-bookings','admin-payments','admin-refunds','admin-discounts','admin-categories','audit']:
            self.assertEqual(self.screen(name,token=self.token).status_code,403,name)
            self.assertEqual(self.screen(name,token=self.orgtoken).status_code,403,name)
            self.assertEqual(self.client.get('/api/screens/'+name).status_code,401,name)
            self.assertEqual(self.screen(name).status_code,200,name)
        for name in ['user-status','verify-organizer','moderate-event','moderate-discount','refund-decision','retry-refund','save-category']:
            self.action(name,self.event['event_id'],{},status=403)

    def test_user_status_requires_existing_user_reason_and_no_self_change(self):
        self.action('user-status',999,{'status':'SUSPENDED','reason':'Check'},self.admin_token,status=404)
        self.action('user-status',self.admin['user_id'],{'status':'SUSPENDED','reason':'Self'},self.admin_token,status=400)
        self.action('user-status',self.other['user_id'],{'status':'SUSPENDED','reason':''},self.admin_token,status=400)
        self.assertEqual(self.db.get('USERS',self.other['user_id'])['account_status'],'ACTIVE')

    def test_suspension_revokes_sessions_and_reactivation_needs_new_login(self):
        self.action('user-status',self.other['user_id'],{'status':'SUSPENDED','reason':'Account verification'},self.admin_token)
        self.assertEqual(self.screen('profile',token=self.other_token).status_code,401)
        self.action('user-status',self.other['user_id'],{'status':'ACTIVE','reason':'Verification completed'},self.admin_token)
        self.assertEqual(self.screen('profile',token=self.other_token).status_code,401)
        login=self.client.post('/api/auth/login',json={'email':'other@example.com','password':'TestPassword123'})
        self.assertEqual(login.status_code,200)
        self.assertEqual(self.screen('profile',token=login.json['token']).status_code,200)
        logs=self.db.rows("SELECT * FROM AUDIT_LOGS WHERE action_type='USER_STATUS_REASON' AND entity_id=:i",i=self.other['user_id'])
        self.assertEqual(len(logs),2)
        self.assertEqual(logs[-1]['new_values']['reason'],'Verification completed')

    def test_organizer_rejection_reason_and_notification(self):
        uid=self.organizer['user_id']
        self.action('verify-organizer',uid,{'status':'REJECTED'},self.admin_token,status=400)
        self.action('verify-organizer',uid,{'status':'REJECTED','reason':'Missing organization details'},self.admin_token)
        self.assertIsNone(self.db.get('ORGANIZERS',uid)['verified_at'])
        log=self.db.one("SELECT * FROM AUDIT_LOGS WHERE action_type='ORGANIZER_REVIEW_REASON' AND entity_id=:i",i=uid)
        self.assertEqual(log['new_values']['reason'],'Missing organization details')
        self.assertTrue(self.db.one('SELECT * FROM NOTIFICATIONS WHERE user_id=:i',i=uid))
        self.action('verify-organizer',uid,{'status':'VERIFIED'},self.admin_token)
        self.assertIsNotNone(self.db.get('ORGANIZERS',uid)['verified_at'])

    def test_suspended_organizer_cannot_be_verified_or_published(self):
        uid=self.organizer['user_id']
        self.db.update('EVENTS',self.event['event_id'],{'event_status':'PENDING_APPROVAL'})
        self.connection.commit()
        self.action('user-status',uid,{'status':'SUSPENDED','reason':'Verification required'},self.admin_token)
        self.action('verify-organizer',uid,{'status':'VERIFIED'},self.admin_token,status=400)
        self.action('moderate-event',self.event['event_id'],{'decision':'Approve'},self.admin_token,status=400)
        self.assertEqual(self.db.get('EVENTS',self.event['event_id'])['event_status'],'PENDING_APPROVAL')

    def test_event_rejection_records_reason_and_review_identity(self):
        self.db.update('EVENTS',self.event['event_id'],{'event_status':'PENDING_APPROVAL'})
        self.connection.commit()
        self.action('moderate-event',self.event['event_id'],{'decision':'Reject'},self.admin_token,status=400)
        self.action('moderate-event',self.event['event_id'],{'decision':'Reject','reason':'Correct the venue details'},self.admin_token)
        event=self.db.get('EVENTS',self.event['event_id'])
        self.assertEqual(event['rejection_reason'],'Correct the venue details')
        self.assertEqual(event['reviewed_by_admin_id'],self.admin['user_id'])
        self.action('moderate-event',self.event['event_id'],{'decision':'Approve'},self.admin_token,status=400)

    def test_categories_reject_missing_ids_cycles_and_non_boolean_flags(self):
        screen = self.screen('admin-categories').json
        self.assertEqual(screen['title'], 'Manage Event Categories')
        self.assertIn(['Category ID', str(self.event['category_id'])], screen['cards'][0]['rows'])
        data={'category_name':'New','is_active':True}
        self.action('save-category',999,data,self.admin_token,status=404)
        self.assertEqual(self.screen('category-editor',999).status_code,404)
        self.action('save-category',data={**data,'is_active':'false'},token=self.admin_token,status=400)
        ident=self.event['category_id']
        self.action('save-category',ident,{**data,'parent_category_id':ident},self.admin_token,status=400)
        self.action('save-category',data=data,token=self.admin_token)
        created=self.db.one("SELECT * FROM CATEGORIES WHERE category_name='New'")
        self.action('save-category',created['category_id'],{**data,'is_active':False},self.admin_token)
        self.assertEqual(self.db.get('CATEGORIES',created['category_id'])['is_active'],0)

    def test_discount_audit_is_readable_scoped_and_includes_reason(self):
        discount=self.db.insert('DISCOUNT_CODES',dict(event_id=self.event['event_id'],created_by_organizer_id=self.organizer['user_id'],code='AUDIT10',discount_type='PERCENT',discount_value=10,minimum_booking_amount=100,maximum_discount_amount=None,usage_limit=5,usage_count=0,valid_from=now(),valid_until=now()+timedelta(days=1),is_active=1))
        self.connection.commit()
        self.action('moderate-discount',discount['discount_code_id'],{'decision':'Deactivate','reason':'Terms need correction'},self.admin_token)
        screen=self.screen('audit',discount['discount_code_id']).json
        self.assertEqual(len(screen['cards']),2)
        for card in screen['cards']:
            self.assertIn(['Discount code','AUDIT10'],card['rows'])
            self.assertIn('IST',card['subtitle'])
        text=' '.join(str(row) for card in screen['cards'] for row in card['rows'])
        self.assertIn('Terms need correction',text)
        self.assertNotIn('password_hash',text)
        self.assertIn('Updated At',text)
        self.assertIn('IST',text)
        self.action('moderate-discount',discount['discount_code_id'],{'decision':'Remove restriction','reason':'Checked revised terms'},self.admin_token)
        self.assertEqual(self.db.get('DISCOUNT_CODES',discount['discount_code_id'])['is_active'],0)

    def test_audit_readonly_and_nested_values_and_dates(self):
        self.db.audit(self.admin['user_id'],'DETAILS_UPDATED','EVENTS',self.event['event_id'],{'permissions':{'edit':False}},{'permissions':{'edit':True},'password_hash':'hidden'})
        self.connection.commit()
        screen=self.screen('audit').json
        rows=screen['cards'][0]['rows']
        self.assertIn(['Permissions','Edit: No → Edit: Yes'],rows)
        self.assertNotIn('hidden',str(screen))
        self.assertEqual(screen['actions'],[])
        self.assertEqual(screen['forms'],[])
        self.action('delete-audit',1,{},self.admin_token,status=404)
        self.assertEqual(fmt('2030-01-01T00:00:00Z'),'01/01/2030 05:30 IST')
        self.assertEqual(fmt('not a date'),'not a date')
