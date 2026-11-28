import unittest
from datetime import datetime, timedelta, date
from decimal import Decimal
from rules import *
from app import create_app
from store import Store
from service import Service
from tests.fake_oracle import TestConnection

class RulesTest(unittest.TestCase):
    def test_refund_boundaries(self):
        start=datetime(2030,1,20)
        for hours,rate in [(168,100),(167,75),(72,75),(71,50),(24,50),(23,0),(-1,0)]:
            self.assertEqual(refund_rate(start,start-timedelta(hours=hours)),rate)
    def test_money(self):
        self.assertEqual(money('9999999999.99'),Decimal('9999999999.99'))
        for value in ['-1','NaN','Infinity','1.001','10000000000']:
            with self.assertRaises(Problem): money(value)
    def test_age(self):
        self.assertEqual(birth_date('2008-11-11',date(2026,11,11)).year,2008)
        for value in ['2008-11-12','2027-01-01','2000-02-30']:
            with self.assertRaises(Problem): birth_date(value,date(2026,11,11))
    def test_schedule(self):
        clock=datetime(2030,1,1); start=datetime(2030,8,1); end=start+timedelta(hours=2)
        for category in ['Conferences','Music','Sports','Seminars','Workshops']:
            opening,closing=schedule(category,start,end,clock=clock)
            self.assertEqual(closing,start-timedelta(hours=24));self.assertGreaterEqual(opening,clock)
        with self.assertRaises(Problem): schedule('Workshops',clock+timedelta(days=20),clock+timedelta(days=21),clock=clock)
    def test_allocation(self):
        for total in ['0','0.01','99.99','100']:
            self.assertEqual(sum(allocate(total,['33.33','33.33','33.34'])),Decimal(total))
        self.assertEqual(refund_amount('99.99',75),Decimal('74.99'))

class ApiTest(unittest.TestCase):
    def setUp(self):
        self.connection=TestConnection(); self.db=Store(self.connection)
        self.app=create_app({'TESTING':True,'CONNECTION_FACTORY':lambda:self.connection}); self.client=self.app.test_client()
        self.organizer,self.orgtoken=self.register('org@example.com','Organizer')
        self.attendee,self.token=self.register('attendee@example.com')
        self.other,self.other_token=self.register('other@example.com')
        self.admin,self.admin_token=self.register('admin@example.com')
        self.db.insert('ADMINS',dict(admin_id=self.admin['user_id'],admin_level='SUPER_ADMIN',created_at=now()))
        self.db.update('ORGANIZERS',self.organizer['user_id'],{'verification_status':'VERIFIED','verified_at':now()})
        c=self.db.insert('CATEGORIES',dict(parent_category_id=None,category_name='Workshops',description=None,is_active=1))
        v=self.db.insert('VENUES',dict(venue_name='Hall',address='Street',city='Mumbai',state='Maharashtra',postal_code=None,latitude=None,longitude=None,capacity=10,contact_number=None,accessibility_info=None))
        self.event=self.db.insert('EVENTS',dict(organizer_id=self.organizer['user_id'],category_id=c['category_id'],venue_id=v['venue_id'],reviewed_by_admin_id=self.admin['user_id'],event_title='Workshop',description='Learn together',event_image_url=None,start_datetime=now()+timedelta(days=30),end_datetime=now()+timedelta(days=30,hours=2),booking_start_datetime=now()-timedelta(days=1),booking_end_datetime=now()+timedelta(days=29),event_status='PUBLISHED',cancellation_reason=None,rejection_reason=None,reviewed_at=now(),created_at=now(),updated_at=now()))
        self.tier=self.db.insert('TICKET_TYPES',dict(event_id=self.event['event_id'],ticket_type_name='General',description=None,price=Decimal('100.00'),total_quantity=2,max_per_booking=2,sales_start_datetime=self.event['booking_start_datetime'],sales_end_datetime=self.event['booking_end_datetime'],is_active=1))
        self.connection.commit()
    def register(self,email,role='Attendee'):
        response=self.client.post('/api/auth/register',json={'email':email,'password':'TestPassword123','full_name':email,'role':role,'organization_name':'Organization'})
        self.assertEqual(response.status_code,201,response.json)
        return response.json['user'],response.json['token']
    def action(self,name,ident=None,data=None,token=None,status=200):
        response=self.client.post('/api/actions/'+name,json={'id':ident,'data':data or {}},headers={'Authorization':'Bearer '+(token or self.token)})
        self.assertEqual(response.status_code,status,response.json)
        return response.json.get('result')
    def reserve(self,qty=1,token=None):
        return self.action('reserve',data={'event_id':self.event['event_id'],'items':[{'ticket_type_id':self.tier['ticket_type_id'],'quantity':qty}]},token=token)['booking_id']
    def pay(self,bid,token=None,key='key'):
        self.action('accept-policy',bid,{'agree':True},token)
        return self.action('test-payment',bid,{'request_key':key,'result':'Successful'},token)
    def test_guest_and_ownership(self):
        self.assertEqual(self.client.get('/api/screens/discover').status_code,200)
        self.assertEqual(self.client.post('/api/actions/wishlist',json={'id':self.event['event_id'],'data':{}}).status_code,401)
        self.action('reserve',data={'event_id':self.event['event_id'],'items':[{'ticket_type_id':self.tier['ticket_type_id'],'quantity':1}]},token=self.orgtoken,status=400)
        bid=self.reserve(); self.action('cancel-unpaid',bid,token=self.other_token,status=403)
    def test_payment_and_idempotency(self):
        bid=self.reserve();self.action('test-payment',bid,{'request_key':'x'},status=400)
        self.pay(bid);self.action('test-payment',bid,{'request_key':'key'})
        self.assertEqual(len(self.db.all('PAYMENTS')),1)
        self.assertEqual(self.db.get('BOOKINGS',bid)['booking_status'],'CONFIRMED')
        self.assertIsNotNone(Service(self.db).tickets(bid)[0]['qr_token'])
    def test_cancel_unpaid(self):
        bid=self.reserve();self.action('cancel-unpaid',bid)
        response=self.client.get('/api/screens/bookings',headers={'Authorization':'Bearer '+self.token})
        self.assertEqual(response.json['cards'],[])
        self.assertEqual(Service(self.db).available(self.tier['ticket_type_id']),2)
        self.assertIsNotNone(self.db.get('BOOKINGS',bid))
    def test_inventory_and_waitlist(self):
        bid=self.reserve(2)
        self.action('reserve',data={'event_id':self.event['event_id'],'items':[{'ticket_type_id':self.tier['ticket_type_id'],'quantity':1}]},token=self.other_token,status=400)
        self.action('waitlist',self.tier['ticket_type_id'],{'quantity':1},self.other_token)
        self.action('cancel-unpaid',bid)
        wait=self.db.all('WAITLISTS')[0];self.assertEqual(wait['waitlist_status'],'OFFERED')
        claimed=self.action('claim-waitlist',wait['waitlist_id'],token=self.other_token)['booking_id']
        self.action('claim-waitlist',wait['waitlist_id'],token=self.other_token,status=400)
        self.assertEqual(self.db.get('BOOKINGS',claimed)['attendee_id'],self.other['user_id'])
    def test_refund_after_attendee_cancellation(self):
        bid=self.reserve();self.pay(bid)
        t=Service(self.db).tickets(bid)[0]
        self.action('cancel-tickets',bid,{'ticket_ids':[t['ticket_id']],'reason':'Plans changed'})
        refund=self.db.all('REFUNDS')[0];self.assertEqual(refund['refund_status'],'PENDING')
        self.action('refund-decision',refund['refund_id'],{'decision':'Approve','reason':'Eligible refund'},self.admin_token)
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_status'],'COMPLETED')
        self.action('cancel-tickets',bid,{'ticket_ids':[t['ticket_id']],'reason':'Duplicate'},status=400)
    def test_discount_scope_and_removal(self):
        d=self.db.insert('DISCOUNT_CODES',dict(event_id=None,created_by_organizer_id=self.organizer['user_id'],code='SAVE10',discount_type='PERCENT',discount_value=10,minimum_booking_amount=100,maximum_discount_amount=None,usage_limit=1,usage_count=0,valid_from=now()-timedelta(days=1),valid_until=now()+timedelta(days=1),is_active=1)); self.connection.commit()
        bid=self.reserve();self.action('apply-discount',bid,{'code':'SAVE10'})
        self.assertEqual(self.db.get('BOOKINGS',bid)['discount_amount'],Decimal('10'))
        self.action('moderate-discount',d['discount_code_id'],{'decision':'Deactivate','reason':''},self.admin_token,status=400)
        self.action('moderate-discount',d['discount_code_id'],{'decision':'Deactivate','reason':'Terms incorrect'},self.admin_token)
        self.assertEqual(self.db.get('BOOKINGS',bid)['discount_amount'],Decimal('10'))
        self.action('apply-discount',bid,{'code':''});self.action('apply-discount',bid,{'code':'SAVE10'},status=400)
    def test_screens(self):
        for screen in ('discover','saved','bookings','notifications','waitlists','profile','organizer','admin','admin-users','admin-discounts','audit'):
            token=self.orgtoken if screen=='organizer' else self.admin_token if screen.startswith('admin') or screen=='audit' else self.token
            response=self.client.get('/api/screens/'+screen,headers={'Authorization':'Bearer '+token})
            self.assertEqual(response.status_code,200,(screen,response.json))

if __name__=='__main__': unittest.main()
