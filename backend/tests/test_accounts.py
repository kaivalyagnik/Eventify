import unittest
from datetime import date
from rules import birth_date, Problem
import tests.test_system as fixtures

class AccountBrowsingTests(unittest.TestCase):
    setUp=fixtures.ApiTest.setUp
    register=fixtures.ApiTest.register
    action=fixtures.ApiTest.action
    reserve=fixtures.ApiTest.reserve

    def tearDown(self): self.connection.raw.close()

    def screen(self,name,token=None,**query):
        return self.client.get('/api/screens/'+name,query_string=query,headers={'Authorization':'Bearer '+token} if token else {})

    def test_guest_restrictions(self):
        self.assertEqual(self.screen('event',id=self.event['event_id']).status_code,200)
        for page in ('saved','waitlists','profile','organizer','admin'):
            self.assertEqual(self.screen(page).status_code,401)
        for command,ident in [('wishlist',self.event['event_id']),('waitlist',self.tier['ticket_type_id'])]:
            response=self.client.post('/api/actions/'+command,json={'id':ident,'data':{'quantity':1}})
            self.assertEqual(response.status_code,401)
        self.assertEqual(self.db.all('WISHLISTS'),[])
        self.assertEqual(self.db.all('WAITLISTS'),[])

    def test_saved_events_are_account_scoped(self):
        event_id = self.event['event_id']
        self.assertEqual(self.screen('event', self.token, id=event_id).json['actions'][0]['label'], 'Save event')
        self.action('wishlist',event_id)
        self.assertEqual(self.screen('event', self.token, id=event_id).json['actions'][0]['label'], 'Remove from saved events')
        self.assertEqual(self.screen('event', self.other_token, id=event_id).json['actions'][0]['label'], 'Save event')
        self.assertEqual(len(self.screen('saved',self.token).json['cards']),1)
        self.assertEqual(self.screen('saved',self.other_token).json['cards'],[])
        self.action('wishlist',self.event['event_id'],token=self.other_token)
        self.action('wishlist',self.event['event_id'])
        self.assertEqual(self.screen('saved',self.token).json['cards'],[])
        self.assertEqual(len(self.screen('saved',self.other_token).json['cards']),1)

    def test_waitlists_are_account_scoped(self):
        self.reserve(2)
        self.action('waitlist',self.tier['ticket_type_id'],{'quantity':1},self.other_token)
        wait=self.db.all('WAITLISTS')[0]
        self.assertEqual(self.screen('waitlists',self.token).json['cards'],[])
        self.assertEqual(len(self.screen('waitlists',self.other_token).json['cards']),1)
        self.action('leave-waitlist',wait['waitlist_id'],status=403)

    def test_search_is_request_scoped_and_roles_restricted(self):
        self.assertEqual(self.screen('discover',query='absent').json['cards'],[])
        self.assertEqual(self.screen('discover',city='Delhi').json['cards'],[])
        self.assertEqual(len(self.screen('discover',self.other_token).json['cards']),1)
        for token in (self.token,self.orgtoken,self.admin_token):
            self.assertEqual(self.screen('discover',token).status_code,200)
        self.assertEqual(self.screen('organizer',self.token).status_code,403)
        self.assertEqual(self.screen('admin',self.orgtoken).status_code,403)

    def test_profile_preserves_preferences_and_account_ownership(self):
        profile = self.screen('profile', self.token).json['forms'][0]
        self.assertEqual(profile['title'], 'Personal information')
        self.assertEqual(profile['submit_label'], 'Save changes')
        uid=self.attendee['user_id']
        self.db.update('ATTENDEES',uid,{'preferences':{'reminders':True,'language':'en'}})
        self.connection.commit()
        self.action('profile',self.other['user_id'],{'full_name':'Changed','date_of_birth':'2000-01-02','reminders':False})
        self.assertEqual(self.db.get('USERS',uid)['full_name'],'Changed')
        self.assertEqual(self.db.get('USERS',self.other['user_id'])['full_name'],'other@example.com')
        self.assertEqual(self.db.get('ATTENDEES',uid)['preferences'],{'reminders':False,'language':'en'})
        self.action('profile',data={'full_name':'Invalid','date_of_birth':'2999-01-01'},status=400)
        self.assertEqual(self.db.get('USERS',uid)['full_name'],'Changed')
        self.action('profile',data={'full_name':'Invalid','reminders':'false'},status=400)

    def test_private_drafts_not_exposed_or_saved(self):
        self.db.update('EVENTS',self.event['event_id'],{'event_status':'DRAFT'})
        self.connection.commit()
        self.assertEqual(self.screen('discover').json['cards'],[])
        self.assertEqual(self.screen('event',self.other_token,id=self.event['event_id']).status_code,403)
        self.action('wishlist',self.event['event_id'],status=404)

class BirthDateTests(unittest.TestCase):
    def test_boundary_and_invalid_types(self):
        self.assertEqual(birth_date('2008-11-12',date(2026,11,12)).date(),date(2008,11,12))
        for value in ('2008-11-13','2027-01-01','2000-02-30','1899-12-31',123,False,[]):
            with self.subTest(value=value), self.assertRaises(Problem):
                birth_date(value,date(2026,11,12))
        self.assertIsNone(birth_date(None))
        self.assertIsNone(birth_date(''))

    def test_leap_day_age(self):
        with self.assertRaises(Problem): birth_date('2008-02-29',date(2026,2,28))
        self.assertEqual(birth_date('2008-02-29',date(2026,3,1)).day,29)
