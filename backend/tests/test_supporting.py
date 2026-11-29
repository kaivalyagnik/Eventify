import unittest
from datetime import timedelta
from unittest.mock import patch
import tests.test_system as fixtures
from service import Service
from rules import now


class SupportingTests(unittest.TestCase):
    setUp=fixtures.ApiTest.setUp
    register=fixtures.ApiTest.register
    action=fixtures.ApiTest.action
    reserve=fixtures.ApiTest.reserve
    pay=fixtures.ApiTest.pay

    def tearDown(self): self.connection.raw.close()

    def screen(self,name,ident=None,token=None):
        return self.client.get('/api/screens/'+name,query_string={'id':ident} if ident else {},headers={'Authorization':'Bearer '+(token or self.token)})

    def waiting(self):
        bid=self.reserve(2)
        self.action('waitlist',self.tier['ticket_type_id'],{'quantity':1},self.other_token)
        return bid,self.db.all('WAITLISTS')[0]

    def member(self):
        user,token=self.register('checkin@example.com','Organizer')
        self.action('invite',self.event['event_id'],{'email':self.db.get('USERS',user['user_id'])['email'],'assigned_role':'Entry staff','checkin':True},self.orgtoken)
        invite=self.db.all('CO_ORGANIZERS')[0]
        self.action('respond-invite',invite['co_organizer_id'],{'status':'ACCEPTED'},token)
        return user,token,invite

    def test_waitlist_appears_only_after_all_open_tiers_sell_out(self):
        tier_id = self.tier['ticket_type_id']
        event_id = self.event['event_id']
        self.reserve(1)
        self.action('waitlist', tier_id, {'quantity': 2}, self.other_token, status=400)

        extra = {**self.tier, 'ticket_type_name': 'VIP'}
        del extra['ticket_type_id']
        vip = self.db.insert('TICKET_TYPES', extra)
        self.connection.commit()
        self.reserve(1)
        forms = self.screen('event', event_id, self.other_token).json['forms']
        self.assertEqual([form['command'] for form in forms], ['reserve'])
        self.action('waitlist', tier_id, {'quantity': 1}, self.other_token, status=400)

        self.action('reserve', data={'event_id': event_id, 'items': [
            {'ticket_type_id': vip['ticket_type_id'], 'quantity': 2},
        ]})
        forms = self.screen('event', event_id, self.other_token).json['forms']
        self.assertEqual({form['id'] for form in forms}, {tier_id, vip['ticket_type_id']})
        self.assertTrue(all(form['submit_label'] == 'Join waitlist' for form in forms))
        self.action('waitlist', tier_id, {'quantity': 1}, self.other_token)

    def test_waitlist_respects_24_hour_cutoff_even_if_sales_are_open(self):
        self.reserve(2)
        clock = now()
        event_id = self.event['event_id']
        tier_id = self.tier['ticket_type_id']
        with patch('service.now', return_value=clock), patch('screens.now', return_value=clock):
            for offset, expected in [(timedelta(hours=24), True),
                                     (timedelta(hours=24, seconds=-1), False)]:
                with self.subTest(offset=offset):
                    self.db.update('EVENTS', event_id, {'start_datetime': clock + offset})
                    self.connection.commit()
                    forms = self.screen('event', event_id, self.other_token).json['forms']
                    self.assertEqual(any(form['command'] == 'waitlist' for form in forms), expected)
            self.action('waitlist', tier_id, {'quantity': 1}, self.other_token, status=400)

    def test_waitlist_claim_and_fulfillment_are_once_only(self):
        bid,wait=self.waiting()
        self.action('waitlist',self.tier['ticket_type_id'],{'quantity':1},self.other_token,status=400)
        self.action('cancel-unpaid',bid)
        offered=self.db.get('WAITLISTS',wait['waitlist_id'])
        self.assertEqual(offered['waitlist_status'],'OFFERED')
        self.action('claim-waitlist',wait['waitlist_id'],status=400)
        claimed=self.action('claim-waitlist',wait['waitlist_id'],token=self.other_token)['booking_id']
        self.action('claim-waitlist',wait['waitlist_id'],token=self.other_token,status=400)
        self.pay(claimed,self.other_token)
        self.assertEqual(self.db.get('WAITLISTS',wait['waitlist_id'])['waitlist_status'],'FULFILLED')
        self.assertEqual(len(self.db.all('WAITLIST_CLAIMS')),1)

    def test_expired_offer_releases_inventory(self):
        bid,wait=self.waiting()
        self.action('cancel-unpaid',bid)
        offered=self.db.get('WAITLISTS',wait['waitlist_id'])
        with patch('service.now',return_value=offered['offer_expires_at']):
            Service(self.db).advance_waitlists()
        self.assertEqual(self.db.get('WAITLISTS',wait['waitlist_id'])['waitlist_status'],'EXPIRED')
        self.assertEqual(Service(self.db).available(self.tier['ticket_type_id']),2)

    def test_disabled_tier_and_cancelled_event_close_waitlists(self):
        bid,wait=self.waiting()
        self.db.update('TICKET_TYPES',self.tier['ticket_type_id'],{'is_active':0})
        self.connection.commit()
        self.action('cancel-unpaid',bid)
        self.assertEqual(self.db.get('WAITLISTS',wait['waitlist_id'])['waitlist_status'],'EXPIRED')
        self.db.update('TICKET_TYPES',self.tier['ticket_type_id'],{'is_active':1})
        self.connection.commit()
        bid,wait=self.waiting()
        wait=self.db.all('WAITLISTS')[-1]
        self.action('event-status',self.event['event_id'],{'decision':'Cancel','reason':'Cancelled'},self.orgtoken)
        self.assertEqual(self.db.get('WAITLISTS',wait['waitlist_id'])['waitlist_status'],'CANCELLED')

    def test_leave_waitlist_and_account_isolation(self):
        bid,wait=self.waiting()
        self.action('leave-waitlist',wait['waitlist_id'],status=403)
        self.action('leave-waitlist',wait['waitlist_id'],token=self.other_token)
        self.assertEqual(self.db.get('WAITLISTS',wait['waitlist_id'])['waitlist_status'],'CANCELLED')
        self.assertEqual(self.screen('waitlists').json['cards'],[])

    def test_notifications_are_private_and_read_timestamp_is_stable(self):
        Service(self.db).db.notice(self.attendee['user_id'],self.event['event_id'],'Notice','Message')
        self.connection.commit()
        notice=self.db.all('NOTIFICATIONS')[0]
        self.action('read-notification',notice['notification_id'],token=self.other_token,status=403)
        self.action('read-notification',notice['notification_id'])
        read=self.db.get('NOTIFICATIONS',notice['notification_id'])['read_at']
        self.action('read-notification',notice['notification_id'])
        self.assertEqual(self.db.get('NOTIFICATIONS',notice['notification_id'])['read_at'],read)
        self.assertEqual(self.screen('notifications',token=self.other_token).json['cards'],[])

    def test_checkin_only_member_can_open_workspace_without_edit_access(self):
        user,token,invite=self.member()
        response=self.screen('manage',self.event['event_id'],token)
        self.assertEqual(response.status_code,200)
        self.assertEqual([a['screen'] for a in response.json['actions']],['checkin'])
        self.assertEqual(response.json['forms'],[])
        self.assertEqual(self.screen('checkin',self.event['event_id'],token).status_code,200)
        for screen in ['event-editor','inventory','team']:
            self.assertEqual(self.screen(screen,self.event['event_id'],token).status_code,403)
        self.action('revoke-invite',invite['co_organizer_id'],token=self.orgtoken)
        self.assertEqual(self.screen('manage',self.event['event_id'],token).status_code,403)
        self.assertEqual(self.screen('checkin',self.event['event_id'],token).status_code,403)

    def test_team_boolean_and_invitation_ownership(self):
        user,token=self.register('team@example.com','Organizer')
        self.action('invite',self.event['event_id'],{'email':self.db.get('USERS',user['user_id'])['email'],'assigned_role':'Staff','edit':'false'},self.orgtoken,status=400)
        self.action('invite',self.event['event_id'],{'email':self.db.get('USERS',user['user_id'])['email'],'assigned_role':'Staff','checkin':True},self.orgtoken)
        invite=self.db.all('CO_ORGANIZERS')[0]
        self.action('respond-invite',invite['co_organizer_id'],{'status':'ACCEPTED'},self.other_token,status=403)
        self.assertEqual(self.screen('checkin',self.event['event_id'],token).status_code,403)
        self.action('respond-invite',invite['co_organizer_id'],{'status':'DECLINED'},token)
        self.assertEqual(self.screen('checkin',self.event['event_id'],token).status_code,403)

    def test_ticket_pass_and_checkin_boundaries_and_duplicate(self):
        user,token,invite=self.member()
        bid=self.reserve(2);self.pay(bid)
        ticket, unchecked = Service(self.db).tickets(bid)
        event_id = self.event['event_id']
        before = self.screen('checkin', event_id, token).json
        self.assertEqual(before['cards'], [])
        self.assertEqual(before['forms'][0]['command'], 'checkin')
        self.assertEqual(before['forms'][0]['fields'][0]['label'], 'Scan ticket QR code')
        self.assertEqual(self.screen('pass',ticket['ticket_id']).status_code,200)
        self.assertEqual(self.screen('pass',ticket['ticket_id'],self.other_token).status_code,403)
        data={'token':ticket['qr_token'],'location':'Main entrance'}
        self.action('checkin',self.event['event_id'],data,token,status=400)
        with patch('service.now',return_value=self.event['start_datetime']-timedelta(hours=2)):
            self.action('checkin', event_id, {'token': ticket['ticket_code']}, token, status=400)
            self.action('checkin',self.event['event_id'],data,token)
            self.action('checkin',self.event['event_id'],data,token,status=400)
        self.assertEqual(len(self.db.all('CHECKINS')),1)
        self.assertEqual(self.db.all('CHECKINS')[0]['checked_in_by'],user['user_id'])
        self.assertEqual(self.db.get('TICKETS',ticket['ticket_id'])['ticket_status'],'USED')
        checked_in, = self.screen('checkin', event_id, token).json['cards']
        self.assertEqual(dict(checked_in['rows'])['Ticket ID'], str(ticket['ticket_id']))
        self.assertEqual(self.db.get('TICKETS', unchecked['ticket_id'])['ticket_status'], 'VALID')
        self.db.update('CHECKINS', self.db.all('CHECKINS')[0]['checkin_id'], {'checkin_status': 'REVERSED'})
        self.connection.commit()
        self.assertEqual(self.screen('checkin', event_id, token).json['cards'], [])

    def test_review_requires_attendance_end_and_valid_rating(self):
        bid=self.reserve();self.pay(bid)
        ticket=Service(self.db).tickets(bid)[0]
        self.assertEqual(self.screen('review',self.event['event_id']).status_code,400)
        with patch('service.now',return_value=self.event['start_datetime']):
            self.action('checkin',self.event['event_id'],{'token':ticket['qr_token']},self.orgtoken)
            self.action('review',self.event['event_id'],{'rating':5},status=400)
        end=self.event['end_datetime']+timedelta(seconds=1)
        with patch('service.now',return_value=end),patch('screens.now',return_value=end):
            self.assertEqual(self.screen('review',self.event['event_id']).status_code,200)
            self.assertEqual(self.screen('review',self.event['event_id'],self.other_token).status_code,400)
            self.action('review',self.event['event_id'],{'rating':6},status=400)
            self.action('review',self.event['event_id'],{'rating':5,'review_title':'Great','review_text':'Enjoyed it'})
            self.action('review',self.event['event_id'],{'rating':4,'review_text':'Updated feedback'})
        self.assertEqual(len(self.db.all('REVIEWS')),1)
        self.assertEqual(self.db.all('REVIEWS')[0]['rating'],4)
