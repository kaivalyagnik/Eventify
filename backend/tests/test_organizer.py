import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from rules import now, schedule, Problem
from service import Service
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

    def test_event_with_pending_dates_is_hidden_from_discover_but_remains_manageable(self):
        eid = self.event['event_id']
        self.db.update('EVENTS',eid,{'event_status':'POSTPONED'})
        self.connection.commit()
        cards = self.client.get('/api/screens/discover').json['cards']
        self.assertFalse(any(action['id'] == eid for card in cards for action in card['actions']))
        organizer = self.client.get('/api/screens/organizer', headers={'Authorization': 'Bearer '+self.orgtoken}).json
        event_card = next(card for card in organizer['cards'] if card['title'] == self.event['event_title'])
        self.assertNotIn('Event ID', dict(event_card['rows']))
        self.assertTrue(any(action['screen'] == 'manage' and action['id'] == eid for action in event_card['actions']))
        details = self.client.get(f'/api/screens/event?id={eid}').json
        self.assertEqual(details['forms'],[])
        self.assertIn(['Schedule','New date pending'],details['cards'][0]['rows'])
        self.assertIn(['Event ID', str(eid)], details['cards'][0]['rows'])

    def test_only_tickets_paid_before_postponement_receive_automatic_full_refund(self):
        eid = self.event['event_id']
        earlier = self.reserve()
        self.db.update('BOOKINGS', earlier, {'discount_amount': 20})
        self.connection.commit()
        self.pay(earlier)
        start = self.event['start_datetime'] + timedelta(days=10)
        self.action('event-status', eid, {
            'decision': 'Postpone', 'reason': 'Venue maintenance',
            'start_datetime': start.isoformat() + 'Z',
            'end_datetime': (start + timedelta(hours=2)).isoformat() + 'Z',
        }, self.orgtoken)
        later = self.reserve(token=self.other_token)
        self.pay(later, self.other_token, key='paid-after-postponement')
        service = Service(self.db)
        earlier_ticket = service.tickets(earlier)[0]['ticket_id']
        later_ticket = service.tickets(later)[0]['ticket_id']
        for bid, token, expected in [(earlier, self.token, True), (later, self.other_token, False)]:
            screen = self.client.get(f'/api/screens/booking?id={bid}', headers={'Authorization': 'Bearer '+token}).json
            self.assertEqual(any(card['title'] == 'Full refund after postponement' for card in screen['cards']), expected)

        with patch('service.now', return_value=start - timedelta(hours=1)):
            for bid, tid, token in [(earlier, earlier_ticket, self.token), (later, later_ticket, self.other_token)]:
                self.action('cancel-tickets', bid, {'ticket_ids': [tid], 'reason': 'Plans changed'}, token)
            self.action('cancel-tickets', earlier, {'ticket_ids': [earlier_ticket], 'reason': 'Retry'}, status=400)

        refund, = self.db.all('REFUNDS')
        self.assertEqual((refund['ticket_id'], refund['refund_amount'], refund['refund_status']),
                         (earlier_ticket, 80, 'COMPLETED'))
        basis = self.db.get('REFUND_BASIS', refund['refund_id'])
        self.assertEqual((basis['automatic'], basis['percentage']), (1, 100))
        self.assertEqual(self.db.get('BOOKINGS', earlier)['booking_status'], 'REFUNDED')
        self.assertEqual(self.db.get('TICKETS', later_ticket)['ticket_status'], 'CANCELLED')
        refunds = self.client.get('/api/screens/admin-refunds', headers={'Authorization': 'Bearer '+self.admin_token}).json
        self.assertTrue(any(card['title'] == 'Automatic policy refund' for card in refunds['cards']))
        self.assertEqual(refunds['forms'], [])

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

    def test_venue_conflict_blocks_creation_but_allows_adjacent_times_and_other_venues(self):
        start = self.event['start_datetime'] + timedelta(minutes=30)
        end = self.event['end_datetime'] + timedelta(minutes=30)
        overlap = self.event_data(start_datetime=start.isoformat()+'Z', end_datetime=end.isoformat()+'Z')
        self.action('save-event', data=overlap, token=self.orgtoken, status=409)
        self.assertEqual(len(self.db.all('EVENTS')), 1)

        self.action('save-event', data={**overlap, 'start_datetime': self.event['end_datetime'].isoformat()+'Z'},
                    token=self.orgtoken)
        self.action('save-venue', data={'venue_name':'Other Hall','address':'Main Road','city':'Ahmedabad',
                                       'state':'Gujarat','capacity':20}, token=self.orgtoken)
        venue = self.db.all('VENUES')[-1]
        self.action('save-event', data={**overlap, 'venue_id': venue['venue_id']}, token=self.orgtoken)

    def test_venue_conflict_is_rechecked_on_approval_and_postponement(self):
        schedule = self.event_data()
        event_ids = []
        for title in ('First review', 'Second review'):
            eid = self.action('save-event', data={**schedule, 'event_title': title}, token=self.orgtoken)['event_id']
            self.action('save-tier', data=self.tier_data(self.db.get('EVENTS', eid)), token=self.orgtoken)
            self.action('submit-event', eid, token=self.orgtoken)
            event_ids.append(eid)

        first, second = event_ids
        self.action('moderate-event', first, {'decision':'Approve'}, self.admin_token)
        self.action('moderate-event', second, {'decision':'Approve'}, self.admin_token, status=409)
        self.assertEqual(self.db.get('EVENTS', second)['event_status'], 'PENDING_APPROVAL')

        original_id = self.event['event_id']
        original_event = self.db.get('EVENTS', original_id)
        original_tier = self.db.get('TICKET_TYPES', self.tier['ticket_type_id'])
        self.action('event-status', original_id, {
            'decision':'Postpone', 'reason':'Venue conflict check',
            'start_datetime':schedule['start_datetime'], 'end_datetime':schedule['end_datetime'],
        }, self.orgtoken, status=409)
        self.assertEqual(self.db.get('EVENTS', original_id), original_event)
        self.assertEqual(self.db.get('TICKET_TYPES', self.tier['ticket_type_id']), original_tier)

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

    def test_cancelled_event_controls_are_hidden_and_workspace_removal_preserves_refunds(self):
        eid = self.event['event_id']
        headers = {'Authorization': 'Bearer '+self.orgtoken}
        bid = self.reserve()
        self.pay(bid)
        self.action('event-status', eid, {'decision':'Cancel', 'reason':'Venue unavailable'}, self.orgtoken)

        manage = self.client.get(f'/api/screens/manage?id={eid}', headers=headers).json
        self.assertFalse({'event-editor', 'checkin'} & {action.get('screen') for action in manage['actions']})
        self.assertEqual(self.client.get(f'/api/screens/event-editor?id={eid}', headers=headers).status_code, 400)
        self.assertEqual(self.client.get(f'/api/screens/checkin?id={eid}', headers=headers).json['forms'], [])
        inventory = self.client.get(f'/api/screens/inventory?id={eid}', headers=headers).json
        self.assertEqual(inventory['actions'], [])
        self.assertTrue(all(not card['actions'] for card in inventory['cards']))

        def workspace_actions():
            cards = self.client.get('/api/screens/organizer', headers=headers).json['cards']
            return [action for card in cards for action in card['actions'] if action['id'] == eid]

        self.assertTrue(any(action.get('command') == 'remove-workspace-event' for action in workspace_actions()))
        self.action('remove-workspace-event', eid, token=self.other_token, status=403)
        for _ in range(2):
            self.action('remove-workspace-event', eid, token=self.orgtoken)
        self.assertEqual(workspace_actions(), [])
        self.assertEqual(self.db.get('EVENTS', eid)['event_status'], 'CANCELLED')
        self.assertEqual(self.db.get('BOOKINGS', bid)['booking_status'], 'REFUNDED')
        self.assertEqual(self.db.all('REFUNDS')[0]['refund_status'], 'COMPLETED')
        self.assertEqual(sum(row['action_type'] == 'EVENT_REMOVED_FROM_WORKSPACE'
                             for row in self.db.all('AUDIT_LOGS')), 1)

    def test_removing_published_event_from_workspace_keeps_it_in_discover(self):
        eid = self.event['event_id']
        self.action('remove-workspace-event', eid, token=self.orgtoken)
        public = self.client.get('/api/screens/discover').json
        self.assertTrue(any(action['id'] == eid for card in public['cards'] for action in card['actions']))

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
