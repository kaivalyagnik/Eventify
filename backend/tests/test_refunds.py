import unittest
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
import tests.test_system as fixtures
from service import Service
from rules import refund_rate


class RefundTests(unittest.TestCase):
    setUp = fixtures.ApiTest.setUp
    register = fixtures.ApiTest.register
    action = fixtures.ApiTest.action
    reserve = fixtures.ApiTest.reserve
    pay = fixtures.ApiTest.pay

    def tearDown(self):
        self.connection.raw.close()

    def cancel(self, hours=168, token=None, quantity=1):
        bid = self.reserve(quantity, token)
        self.pay(bid, token, key='paid-'+str(bid))
        tickets = Service(self.db).tickets(bid)
        clock = self.event['start_datetime']-timedelta(hours=hours)
        frozen = patch('service.now', return_value=clock)
        frozen.start()
        self.addCleanup(frozen.stop)
        self.action('cancel-tickets', bid, {'ticket_ids': [tickets[0]['ticket_id']], 'reason': 'Plans changed'}, token)
        refund = self.db.one('SELECT * FROM REFUNDS WHERE ticket_id=:t', t=tickets[0]['ticket_id'])
        return bid, tickets, refund

    def decide(self, refund, decision, status=200, reason='Checked cancellation policy'):
        self.action('refund-decision', refund['refund_id'], {'decision': decision, 'reason': reason}, self.admin_token, status)

    def test_exact_policy_boundaries(self):
        start = self.event['start_datetime']
        for seconds, expected in [(604800,100),(604799,75),(259200,75),(259199,50),(86400,50),(86399,0),(0,0)]:
            self.assertEqual(refund_rate(start,start-timedelta(seconds=seconds)),expected)

    def test_discounted_amount_frozen_at_cancellation_and_reason_audited(self):
        bid=self.reserve()
        self.db.update('BOOKINGS',bid,{'discount_amount':Decimal('10')})
        self.connection.commit()
        self.pay(bid)
        tid=Service(self.db).tickets(bid)[0]['ticket_id']
        requested=self.event['start_datetime']-timedelta(days=5)
        with patch('service.now',return_value=requested):
            self.action('cancel-tickets',bid,{'ticket_ids':[tid],'reason':'Travel changed'})
        refund=self.db.all('REFUNDS')[0]
        self.assertEqual(refund['refund_amount'],Decimal('67.50'))
        with patch('service.now',return_value=self.event['start_datetime']-timedelta(hours=1)):
            self.decide(refund,'Approve',reason='Verified the original cancellation timestamp')
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_amount'],Decimal('67.50'))
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_status'],'COMPLETED')
        log=self.db.one("SELECT * FROM AUDIT_LOGS WHERE action_type='REFUND_DECISION_REASON' AND entity_id=:i",i=refund['refund_id'])
        self.assertEqual(log['new_values']['reason'],'Verified the original cancellation timestamp')

    def test_review_hold_failure_retry_and_duplicate_completion(self):
        bid,tickets,refund=self.cancel(hours=72)
        self.assertEqual(refund['refund_amount'],75)
        self.decide(refund,'Needs review')
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_status'],'UNDER_REVIEW')
        self.decide(refund,'Fail processing')
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['attempt_count'],1)
        self.decide(refund,'Approve')
        completed=self.db.get('REFUNDS',refund['refund_id'])
        self.assertEqual(completed['attempt_count'],2)
        Service(self.db).settle_refunds()
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id']),completed)
        self.decide(refund,'Approve',status=400)
        self.assertEqual(len(self.db.all('REFUNDS')),1)
        self.action('cancel-tickets',bid,{'ticket_ids':[tickets[0]['ticket_id']],'reason':'Again'},status=400)

    def test_rejection_requires_reason_and_is_terminal(self):
        bid,tickets,refund=self.cancel()
        self.decide(refund,'Reject',status=400,reason='')
        self.decide(refund,'Reject',reason='Request failed verification')
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_status'],'REJECTED')
        self.assertEqual(self.db.get('TICKETS',tickets[0]['ticket_id'])['ticket_status'],'CANCELLED')
        self.decide(refund,'Approve',status=400)

    def legacy_admin_refund(self, hours=168):
        bid, tickets, refund = self.cancel(hours=hours)
        self.db.update('BOOKINGS', bid, {'attendee_id': self.admin['user_id']})
        self.db.update('REFUND_BASIS', refund['refund_id'], {'automatic': 1})
        self.db.update('REFUNDS', refund['refund_id'], {'refund_status': 'PROCESSING'})
        Service(self.db).settle_refunds()
        self.connection.commit()
        return bid, tickets, self.db.get('REFUNDS', refund['refund_id'])

    def test_legacy_admin_own_refund_is_automatic_and_cannot_be_reviewed(self):
        bid,tickets,refund=self.legacy_admin_refund(hours=24)
        self.assertEqual(refund['refund_amount'],50)
        self.assertEqual(refund['refund_status'],'COMPLETED')
        self.assertEqual(self.db.get('REFUND_BASIS',refund['refund_id'])['automatic'],1)
        self.decide(refund,'Reject',status=403)

    def test_automatic_retry_keeps_amount_and_finishes_once(self):
        bid,tickets,refund=self.legacy_admin_refund()
        self.db.update('REFUNDS',refund['refund_id'],{'refund_status':'FAILED','completed_at':None,'gateway_refund_id':None})
        self.db.update('TICKETS',tickets[0]['ticket_id'],{'ticket_status':'CANCELLED'})
        self.connection.commit()
        self.action('retry-refund',refund['refund_id'],token=self.admin_token)
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_amount'],100)
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_status'],'COMPLETED')
        self.action('retry-refund',refund['refund_id'],token=self.admin_token,status=400)

    def test_zero_refund_and_partial_history(self):
        bid,tickets,refund=self.cancel(quantity=2)
        self.decide(refund,'Approve')
        with patch('service.now',return_value=self.event['start_datetime']-timedelta(hours=23)):
            self.action('cancel-tickets',bid,{'ticket_ids':[tickets[1]['ticket_id']],'reason':'Late change'})
        self.assertEqual(len(self.db.all('REFUNDS')),1)
        self.assertEqual(self.db.get('BOOKINGS',bid)['booking_status'],'PARTIALLY_REFUNDED')

    def test_free_ticket_cancellation_has_no_refund(self):
        self.db.update('TICKET_TYPES',self.tier['ticket_type_id'],{'price':0})
        self.connection.commit()
        bid,tickets,refund=self.cancel()
        self.assertIsNone(refund)
        self.assertEqual(self.db.get('BOOKINGS',bid)['booking_status'],'CANCELLED')

    def test_missing_basis_returns_validation_error(self):
        bid,tickets,refund=self.cancel()
        self.db.execute('DELETE FROM REFUND_BASIS WHERE refund_id=:i',i=refund['refund_id'])
        self.connection.commit()
        self.decide(refund,'Approve',status=400)

    def test_inconsistent_amount_is_escalated_and_audited(self):
        bid,tickets,refund=self.cancel()
        self.db.update('REFUNDS',refund['refund_id'],{'refund_amount':99})
        self.connection.commit()
        self.decide(refund,'Approve')
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_status'],'ESCALATED')
        self.assertEqual(self.db.get('TICKETS',tickets[0]['ticket_id'])['ticket_status'],'CANCELLED')
        self.assertTrue(self.db.one("SELECT * FROM AUDIT_LOGS WHERE action_type='REFUND_ESCALATED' AND entity_id=:i",i=refund['refund_id']))

    def test_cross_account_and_used_ticket_cancellation_rejected(self):
        bid=self.reserve()
        self.pay(bid)
        tid=Service(self.db).tickets(bid)[0]['ticket_id']
        data={'ticket_ids':[tid],'reason':'Cancel'}
        self.action('cancel-tickets',bid,data,self.other_token,status=403)
        self.action('cancel-tickets',bid,{'ticket_ids':'invalid','reason':'Cancel'},status=400)
        self.db.update('TICKETS',tid,{'ticket_status':'USED'})
        self.connection.commit()
        self.action('cancel-tickets',bid,data,status=400)
        self.assertEqual(self.db.all('REFUNDS'),[])

    def test_refund_cannot_exceed_remaining_payment(self):
        bid,tickets,refund=self.cancel(quantity=2)
        self.decide(refund,'Approve')
        self.db.update('PAYMENTS',refund['payment_id'],{'amount':150})
        self.connection.commit()
        with patch('service.now',return_value=self.event['start_datetime']-timedelta(days=7)):
            self.action('cancel-tickets',bid,{'ticket_ids':[tickets[1]['ticket_id']],'reason':'Second ticket'})
            second=self.db.one('SELECT * FROM REFUNDS WHERE ticket_id=:t',t=tickets[1]['ticket_id'])
            self.decide(second,'Approve')
        self.assertEqual(self.db.get('REFUNDS',second['refund_id'])['refund_status'],'ESCALATED')

    def test_frozen_paid_share_must_match_ticket(self):
        bid,tickets,refund=self.cancel()
        self.db.update('REFUND_BASIS',refund['refund_id'],{'paid_share':50})
        self.db.update('REFUNDS',refund['refund_id'],{'refund_amount':50})
        self.connection.commit()
        self.decide(refund,'Approve')
        self.assertEqual(self.db.get('REFUNDS',refund['refund_id'])['refund_status'],'ESCALATED')

    def test_organizer_cancel_refunds_only_remaining_valid_tickets(self):
        bid=self.reserve(2)
        self.pay(bid)
        tickets=Service(self.db).tickets(bid)
        self.db.update('TICKETS',tickets[0]['ticket_id'],{'ticket_status':'USED'})
        self.connection.commit()
        self.action('event-status',self.event['event_id'],{'decision':'Cancel','reason':'Venue unavailable'},self.orgtoken)
        refunds=self.db.all('REFUNDS')
        self.assertEqual(len(refunds),1)
        self.assertEqual(refunds[0]['ticket_id'],tickets[1]['ticket_id'])
        self.assertEqual(refunds[0]['refund_amount'],100)
        self.assertEqual(refunds[0]['refund_status'],'COMPLETED')
        self.assertEqual(self.db.get('TICKETS',tickets[0]['ticket_id'])['ticket_status'],'USED')
        self.action('event-status',self.event['event_id'],{'decision':'Cancel','reason':'Again'},self.orgtoken,status=400)
