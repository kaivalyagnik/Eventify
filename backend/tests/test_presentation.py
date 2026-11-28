import unittest
import tests.test_system as fixtures
from screens import Screens, display_text
from service import Service
from app import create_app

class PresentationTests(unittest.TestCase):
    setUp=fixtures.ApiTest.setUp
    register=fixtures.ApiTest.register
    action=fixtures.ApiTest.action
    reserve=fixtures.ApiTest.reserve
    def tearDown(self): self.connection.raw.close()

    def test_images_follow_category_and_custom_cover(self):
        screen=Screens(Service(self.db))
        covers=set()
        for name in ['Conferences','Music','Sports','Seminars','Workshops']:
            c=self.db.insert('CATEGORIES',dict(parent_category_id=None,category_name=name+' category',description=None,is_active=1))
            covers.add(screen.event_image({**self.event,'category_id':c['category_id']}))
        self.assertEqual(len(covers),5)
        self.assertEqual(screen.event_image({**self.event,'event_image_url':'https://example.com/cover.jpg'}),'https://example.com/cover.jpg')
        response=self.client.get('/api/screens/discover')
        self.assertIn('image',response.json['cards'][0])
        for name in ['conferences','music','sports','seminars','workshops']:
            response=self.client.get('/media/events/'+name+'.jpg')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.mimetype,'image/jpeg')
            response.close()
        self.assertEqual(self.client.get('/media/events/../../.env').status_code,404)

    def test_confirmation_has_no_result_picker_and_requires_policy(self):
        bid=self.reserve()
        self.action('confirm-booking',bid,{'request_key':'before-policy'},status=400)
        headers = {'Authorization':'Bearer '+self.token}
        booking = self.client.get('/api/screens/booking',query_string={'id':bid},headers=headers).json
        event = self.client.get('/api/screens/event',query_string={'id':self.event['event_id']}).json
        event_policy = next(c['policy_table'] for c in event['cards'] if 'policy_table' in c)
        checkout_policy = next(c['policy_table'] for c in booking['cards'] if 'policy_table' in c)
        self.assertEqual(checkout_policy,event_policy)
        self.assertEqual([row[1] for row in event_policy['rows']],
                         ['100%','75%','50%','No refund','100% for remaining valid tickets',
                          'Automatic refund of 100% of the ticket amount paid if payment was made before the schedule change'])
        self.assertEqual(event_policy['rows'][-1][0],
                         'Attendee cancels a valid ticket after the organizer postpones the event')
        self.action('accept-policy',bid,{'agree':True})
        response=self.client.get('/api/screens/booking',query_string={'id':bid},headers={'Authorization':'Bearer '+self.token})
        self.assertTrue(any(a.get('command')=='confirm-booking' for a in response.json['forms']))
        self.assertFalse(any(f.get('key')=='result' for form in response.json['forms'] for f in form['fields']))
        self.assertNotIn('test records',response.get_data(as_text=True).lower())
        self.action('confirm-booking',bid,{'request_key':'confirmed','result':'Declined'})
        self.assertEqual(self.db.get('BOOKINGS',bid)['booking_status'],'CONFIRMED')
        self.action('confirm-booking',bid,{'request_key':'confirmed'})
        self.assertEqual(len(self.db.all('PAYMENTS')),1)

    def test_legacy_messages_are_cleaned_only_for_display(self):
        self.assertEqual(display_text('Test payment declined. No money moved.'),'Payment declined.')
        self.assertEqual(display_text('Your tickets are ready. Test payment only; no money moved.'),'Your tickets are ready.')
