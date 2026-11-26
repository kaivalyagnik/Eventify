import unittest
from datetime import datetime, timedelta
from rules import now, schedule, Problem
import tests.test_system as fixtures

class OrganizerTests(unittest.TestCase):
    setUp=fixtures.ApiTest.setUp
    register=fixtures.ApiTest.register
    action=fixtures.ApiTest.action
    reserve=fixtures.ApiTest.reserve
    pay=fixtures.ApiTest.pay

    def tearDown(self): self.connection.raw.close()

    def test_postponement_requires_dates_and_keeps_event_in_discover(self):
        eid = self.event['event_id']
        bid = self.reserve()
        self.pay(bid)
        original = self.db.get('EVENTS',eid)
        request = {'decision':'Postpone','reason':'Venue maintenance'}
        self.action('event-status',eid,request,self.orgtoken,status=400)
        self.assertEqual(self.db.get('EVENTS',eid),original)
        start = original['start_datetime'] + timedelta(days=10)
        end = start + timedelta(hours=3)
        self.action('event-status',eid,{
            **request, 'start_datetime':start.isoformat()+'Z', 'end_datetime':end.isoformat()+'Z',
        },self.orgtoken)
        event = self.db.get('EVENTS',eid)
        self.assertEqual((event['start_datetime'],event['end_datetime'],event['event_status']),
                         (start,end,'PUBLISHED'))
        closing = start-timedelta(hours=24)
        self.assertEqual(event['booking_end_datetime'],closing)
        self.assertEqual(self.db.get('TICKET_TYPES',self.tier['ticket_type_id'])['sales_end_datetime'],closing)
        self.assertEqual(self.db.get('BOOKINGS',bid)['booking_status'],'CONFIRMED')
        self.assertTrue(any(card['title']==original['event_title']
                            for card in self.client.get('/api/screens/discover').json['cards']))
        self.assertTrue(any('New schedule:' in n['message'] for n in self.db.all('NOTIFICATIONS')))

    def test_previously_published_postponed_event_remains_visible_without_old_dates(self):
        eid = self.event['event_id']
        self.db.update('EVENTS',eid,{'event_status':'POSTPONED','end_datetime':now()-timedelta(days=1),
                                   'start_datetime':now()-timedelta(days=2)})
        self.connection.commit()
        cards = self.client.get('/api/screens/discover').json['cards']
        self.assertIn('New date pending',cards[0]['subtitle'])
        details = self.client.get(f'/api/screens/event?id={eid}').json
        self.assertEqual(details['forms'],[])
        self.assertIn(['Schedule','New date pending'],details['cards'][0]['rows'])

    def event_data(self,**changes):
        result={key:self.event[key] for key in ('category_id','venue_id','event_title','description')}
        result.update(start_datetime=(now()+timedelta(days=60)).isoformat()+'Z',end_datetime=(now()+timedelta(days=60,hours=2)).isoformat()+'Z')
        result.update(changes)
        return result

    def tier_data(self,event,**changes):
        result=dict(event_id=event['event_id'],ticket_type_name='New tier',price='100',total_quantity=2,max_per_booking=2,sales_start_datetime=max(event['booking_start_datetime'],now()+timedelta(minutes=1)).isoformat()+'Z',sales_end_datetime=event['booking_end_datetime'].isoformat()+'Z',is_active=True)
        result.update(changes)
        return result

    def test_create_venue_event_ticket_submit_publish(self):
        self.action('save-venue',data={'venue_name':'New Hall','address':'Main Road','city':'Ahmedabad','state':'Gujarat','capacity':20},token=self.orgtoken)
        venue=self.db.all('VENUES')[-1]
        event_id=self.action('save-event',data=self.event_data(venue_id=venue['venue_id']),token=self.orgtoken)['event_id']
        event=self.db.get('EVENTS',event_id)
        self.assertEqual(event['event_status'],'DRAFT')
        self.assertEqual(event['booking_end_datetime'],event['start_datetime']-timedelta(hours=24))
        self.action('save-tier',data=self.tier_data(event),token=self.orgtoken)
        self.action('submit-event',event_id,token=self.orgtoken)
        self.action('moderate-event',event_id,{'decision':'Approve'},self.admin_token)
        response=self.client.get('/api/screens/discover?city=Ahmedabad')
        self.assertIn('Ahmedabad',response.json['cities'])
        self.assertEqual(len(response.json['cards']),1)
        self.assertEqual(self.db.get('EVENTS',event_id)['event_status'],'PUBLISHED')

    def test_approval_allows_opening_passed_while_reviewing(self):
        self.db.update('EVENTS',self.event['event_id'],{'event_status':'DRAFT'})
        self.connection.commit()
        self.action('submit-event',self.event['event_id'],token=self.orgtoken)
        self.action('moderate-event',self.event['event_id'],{'decision':'Approve'},self.admin_token)
        self.assertEqual(self.db.get('EVENTS',self.event['event_id'])['event_status'],'PUBLISHED')

    def test_verification_and_active_tickets_required(self):
        self.db.update('EVENTS',self.event['event_id'],{'event_status':'DRAFT'})
        self.db.update('ORGANIZERS',self.organizer['user_id'],{'verification_status':'PENDING'})
        self.connection.commit()
        self.action('submit-event',self.event['event_id'],token=self.orgtoken,status=400)
        self.action('verify-organizer',self.organizer['user_id'],{'status':'VERIFIED'},self.admin_token)
        self.db.update('TICKET_TYPES',self.tier['ticket_type_id'],{'is_active':0})
        self.connection.commit()
        self.action('submit-event',self.event['event_id'],token=self.orgtoken,status=400)

    def test_reschedule_requires_matching_ticket_windows(self):
        self.action('save-event',self.event['event_id'],self.event_data(),self.orgtoken)
        self.action('submit-event',self.event['event_id'],token=self.orgtoken,status=400)
        updated=self.db.get('EVENTS',self.event['event_id'])
        self.action('save-tier',self.tier['ticket_type_id'],self.tier_data(updated),self.orgtoken)
        self.action('submit-event',self.event['event_id'],token=self.orgtoken)

    def test_capacity_and_ownership(self):
        self.action('save-tier',data=self.tier_data(self.event,total_quantity=11),token=self.orgtoken,status=400)
        self.action('save-event',self.event['event_id'],self.event_data(),self.other_token,status=403)
        other,token=self.register('second-organizer@example.com','Organizer')
        self.action('save-tier',data=self.tier_data(self.event),token=token,status=403)
        self.action('save-tier',999999,data=self.tier_data(self.event),token=self.orgtoken,status=404)
        self.reserve(2)
        self.action('save-tier',self.tier['ticket_type_id'],self.tier_data(self.event,total_quantity=1,max_per_booking=1),self.orgtoken,status=400)

    def test_own_event_booking_and_other_organizer_booking(self):
        self.reserve(token=self.token)
        self.action('reserve',data={'event_id':self.event['event_id'],'items':[{'ticket_type_id':self.tier['ticket_type_id'],'quantity':1}]},token=self.orgtoken,status=400)
        other,token=self.register('booking-organizer@example.com','Organizer')
        booking=self.reserve(token=token)
        self.assertEqual(self.db.get('BOOKINGS',booking)['attendee_id'],other['user_id'])

    def test_rejected_event_can_be_corrected_and_cancelled_cannot(self):
        self.db.update('EVENTS',self.event['event_id'],{'event_status':'REJECTED','rejection_reason':'Fix details'})
        self.connection.commit()
        self.action('save-event',self.event['event_id'],self.event_data(),self.orgtoken)
        self.assertIsNone(self.db.get('EVENTS',self.event['event_id'])['rejection_reason'])
        self.db.update('EVENTS',self.event['event_id'],{'event_status':'CANCELLED','cancellation_reason':'Cancelled'})
        self.connection.commit()
        self.action('save-event',self.event['event_id'],self.event_data(),self.orgtoken,status=400)

    def test_admin_rechecks_tickets_and_capacity_at_approval(self):
        self.db.update('EVENTS',self.event['event_id'],{'event_status':'DRAFT'})
        self.connection.commit()
        self.action('submit-event',self.event['event_id'],token=self.orgtoken)
        self.db.update('TICKET_TYPES',self.tier['ticket_type_id'],{'is_active':0})
        self.connection.commit()
        self.action('moderate-event',self.event['event_id'],{'decision':'Approve'},self.admin_token,status=400)
        self.db.update('TICKET_TYPES',self.tier['ticket_type_id'],{'is_active':1})
        self.db.update('VENUES',self.event['venue_id'],{'capacity':1})
        self.connection.commit()
        self.action('moderate-event',self.event['event_id'],{'decision':'Approve'},self.admin_token,status=400)

    def test_venue_edits_preserve_coordinates_and_capacity(self):
        venue=self.db.get('VENUES',self.event['venue_id'])
        self.db.update('VENUES',venue['venue_id'],{'latitude':19.07,'longitude':72.87})
        self.connection.commit()
        data={**venue,'capacity':10}
        self.action('save-venue',venue['venue_id'],data,self.orgtoken,status=403)
        self.action('save-venue',venue['venue_id'],{**data,'capacity':1},self.admin_token,status=400)
        self.action('save-venue',venue['venue_id'],data,self.admin_token)
        updated=self.db.get('VENUES',venue['venue_id'])
        self.assertAlmostEqual(float(updated['latitude']),19.07)
        self.assertAlmostEqual(float(updated['longitude']),72.87)


class HostingWindowTests(unittest.TestCase):
    def test_category_minima_and_defaults(self):
        clock=datetime(2030,1,1)
        start=datetime(2031,1,1)
        for category,expected in [('Conferences',datetime(2030,7,1)),('Music',datetime(2030,11,1)),('Sports',datetime(2030,11,1)),('Seminars',datetime(2030,12,1)),('Workshops',datetime(2030,12,1))]:
            with self.subTest(category=category):
                opening,closing=schedule(category,start,start+timedelta(hours=2),clock=clock)
                self.assertEqual(opening,expected)
                self.assertEqual(closing,start-timedelta(hours=24))
        for category,days in [('Conferences',80),('Music',20),('Sports',20),('Seminars',13),('Workshops',20)]:
            with self.subTest(category=category),self.assertRaises(Problem):
                schedule(category,clock+timedelta(days=days),clock+timedelta(days=days,hours=2),clock=clock)
        with self.assertRaises(Problem):
            schedule('Workshops',clock-timedelta(days=1),clock,clock=clock)
