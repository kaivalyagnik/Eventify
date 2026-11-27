import unittest
from datetime import timedelta
from unittest.mock import patch
import tests.test_system as fixtures
from rules import now
from service import Service


class BookingTests(unittest.TestCase):
    setUp = fixtures.ApiTest.setUp
    register = fixtures.ApiTest.register
    action = fixtures.ApiTest.action
    reserve = fixtures.ApiTest.reserve

    def tearDown(self):
        self.connection.raw.close()

    def screen(self, name, bid, token=None):
        return self.client.get('/api/screens/' + name, query_string={'id': bid},
                               headers={'Authorization': 'Bearer ' + (token or self.token)})

    def confirm(self, bid, key='confirm', **data):
        return self.action('confirm-booking', bid, {'request_key': key, **data})

    def test_details_are_saved_atomically_with_confirmation(self):
        bid = self.reserve(2)
        self.action('accept-policy', bid, {'agree': True})
        tickets = Service(self.db).tickets(bid)
        data = {}
        for index, ticket in enumerate(tickets):
            data['holder_name_' + str(ticket['ticket_id'])] = 'Guest ' + str(index)
            data['holder_email_' + str(ticket['ticket_id'])] = 'guest' + str(index) + '@example.com'
        invalid = {**data, 'holder_email_' + str(tickets[-1]['ticket_id']): 'invalid'}
        self.action('confirm-booking', bid, {'request_key': 'invalid', **invalid}, status=400)
        self.assertEqual(self.db.all('PAYMENTS'), [])
        for ticket in tickets:
            self.assertEqual(self.db.get('TICKET_HOLDERS', ticket['ticket_id'])['full_name'], self.attendee['full_name'])
        self.confirm(bid, **data)
        self.confirm(bid, **data)
        self.assertEqual(len(self.db.all('PAYMENTS')), 1)
        for index, ticket in enumerate(Service(self.db).tickets(bid)):
            self.assertEqual(ticket['ticket_status'], 'VALID')
            self.assertTrue(ticket['qr_token'])
            holder = self.db.get('TICKET_HOLDERS', ticket['ticket_id'])
            self.assertEqual(holder['full_name'], 'Guest ' + str(index))
            self.assertEqual(holder['paid_share'], 100)

    def test_policy_must_be_explicit_and_current(self):
        bid = self.reserve()
        for agree in [False, 'true', 1, None]:
            self.action('accept-policy', bid, {'agree': agree}, status=400)
        self.action('accept-policy', bid, {'agree': True})
        self.db.update('BOOKING_TERMS', bid, {'policy_version': 'OLD'})
        self.connection.commit()
        self.action('confirm-booking', bid, {'request_key': 'old'}, status=400)
        self.assertEqual(self.screen('booking', bid).json['forms'][0]['command'], 'accept-policy')
        self.action('accept-policy', bid, {'agree': True})
        self.db.update('EVENTS', self.event['event_id'], {'start_datetime': self.event['start_datetime'] + timedelta(days=1), 'end_datetime': self.event['end_datetime'] + timedelta(days=1)})
        self.connection.commit()
        self.action('confirm-booking', bid, {'request_key': 'rescheduled'}, status=400)

    def test_exports_and_pass_require_confirmation_and_ownership(self):
        bid = self.reserve()
        tid = Service(self.db).tickets(bid)[0]['ticket_id']
        header = {'Authorization': 'Bearer ' + self.token}
        self.assertEqual(self.screen('receipt', bid).status_code, 400)
        self.assertEqual(self.screen('pass', tid).status_code, 400)
        self.assertEqual(self.client.get('/api/calendar/' + str(bid), headers=header).status_code, 400)
        actions = self.screen('booking', bid).json['actions']
        self.assertFalse(any(a.get('screen') == 'receipt' or a.get('export') for a in actions))
        self.action('accept-policy', bid, {'agree': True})
        self.confirm(bid)
        self.assertTrue(self.screen('receipt', bid).json['print'])
        self.assertEqual(self.screen('pass', tid).status_code, 200)
        calendar = self.client.get('/api/calendar/' + str(bid), headers=header)
        self.assertEqual(calendar.status_code, 200)
        self.assertIn('BEGIN:VEVENT', calendar.text)
        self.assertEqual(self.screen('receipt', bid, self.other_token).status_code, 403)
        self.action('confirm-booking', bid, {'request_key': 'confirm'}, self.other_token, status=403)

    def test_expiry_releases_inventory_and_rejects_confirmation(self):
        bid = self.reserve(2)
        self.action('accept-policy', bid, {'agree': True})
        expiry = self.db.get('BOOKINGS', bid)['expires_at']
        with patch('service.now', return_value=expiry):
            Service(self.db).expire()
        self.connection.commit()
        self.assertEqual(self.db.get('BOOKINGS', bid)['booking_status'], 'EXPIRED')
        self.assertEqual(Service(self.db).available(self.tier['ticket_type_id']), 2)
        active = self.reserve()
        cards = self.screen('bookings', active).json['cards']
        self.assertEqual([card['actions'][0]['id'] for card in cards], [active])
        self.action('confirm-booking', bid, {'request_key': 'expired'}, status=400)
        self.assertEqual(self.db.all('PAYMENTS'), [])

    def test_checkout_records_supported_payment_methods_and_confirms_immediately(self):
        for method, label in [('upi', 'UPI'), ('card', 'Debit/Credit Card')]:
            with self.subTest(method=method):
                bid = self.reserve()
                self.action('accept-policy', bid, {'agree': True})
                checkout = self.screen('booking', bid).json['forms'][0]
                self.assertNotIn('note', checkout)
                options = next(field for field in checkout['fields'] if field['key'] == 'payment_method')['options']
                self.assertEqual([option['value'] for option in options], ['upi', 'card', 'netbanking'])
                self.assertEqual(options[-1]['label'], 'Netbanking')
                self.assertFalse(options[-1]['enabled'])
                self.action('confirm-booking', bid, {'request_key': 'netbanking', 'payment_method': 'netbanking'}, status=400)
                self.assertEqual(Service(self.db).payments(bid), [])
                self.confirm(bid, key=method, payment_method=method)
                payment, = Service(self.db).payments(bid)
                self.assertEqual((payment['payment_method'], payment['payment_status']), (label, 'SUCCESS'))
                self.assertEqual(self.screen('booking', bid).json['title'], 'Booking confirmed')

    def test_admin_can_review_booking_without_access_to_attendee_exports(self):
        bid = self.reserve()
        self.action('accept-policy', bid, {'agree': True})
        self.confirm(bid)
        ticket = Service(self.db).tickets(bid)[0]
        tid = ticket['ticket_id']

        overview = self.screen('booking', bid, self.admin_token)
        self.assertEqual(overview.status_code, 200)
        self.assertNotIn(ticket['ticket_code'], overview.text)
        self.assertNotIn(ticket['qr_token'], overview.text)
        self.assertFalse(any(a.get('screen') == 'receipt' or a.get('export') for a in overview.json['actions']))
        self.assertEqual(self.screen('pass', tid, self.admin_token).status_code, 403)
        self.assertEqual(self.screen('receipt', bid, self.admin_token).status_code, 403)
        self.assertEqual(self.client.get(
            '/api/calendar/' + str(bid),
            headers={'Authorization': 'Bearer ' + self.admin_token},
        ).status_code, 403)

        self.action('cancel-tickets', bid, {'ticket_ids': [tid], 'reason': 'Cannot attend'})
        audit = self.client.get('/api/screens/audit', headers={
            'Authorization': 'Bearer ' + self.admin_token,
        })
        self.assertEqual(audit.status_code, 200)
        self.assertNotIn(ticket['qr_token'], audit.text)
        self.assertNotIn(ticket['ticket_code'], audit.text)

    def test_decline_retry_and_delayed_confirmation(self):
        bid = self.reserve()
        self.action('accept-policy', bid, {'agree': True})
        self.action('test-payment', bid, {'request_key': 'decline', 'result': 'Declined'})
        self.assertEqual(self.db.get('BOOKINGS', bid)['booking_status'], 'PENDING_PAYMENT')
        self.action('test-payment', bid, {'request_key': 'delay', 'result': 'Awaiting confirmation'})
        payments = Service(self.db).payments(bid)
        self.assertTrue(all(p['gateway_transaction_id'] for p in payments))
        self.assertEqual(len({p['gateway_transaction_id'] for p in payments}), len(payments))
        self.action('cancel-unpaid', bid, status=400)
        self.action('confirm-booking', bid, {'request_key': 'duplicate'}, status=400)
        with patch('service.now', return_value=now() + timedelta(seconds=21)):
            Service(self.db).settle_payments()
            Service(self.db).settle_payments()
        self.connection.commit()
        self.assertEqual(self.db.get('BOOKINGS', bid)['booking_status'], 'CONFIRMED')
        self.assertEqual(len([p for p in Service(self.db).payments(bid) if p['payment_status'] == 'SUCCESS']), 1)

    def test_unpaid_cancel_is_hidden_and_cannot_be_confirmed(self):
        bid = self.reserve(2)
        self.action('accept-policy', bid, {'agree': True})
        self.action('cancel-unpaid', bid)
        self.assertEqual(self.screen('bookings', bid).json['cards'], [])
        self.assertEqual(Service(self.db).available(self.tier['ticket_type_id']), 2)
        self.action('confirm-booking', bid, {'request_key': 'cancelled'}, status=400)
        self.assertEqual(self.db.all('PAYMENTS'), [])

    def test_hold_cannot_outlast_booking_close(self):
        closing = now() + timedelta(minutes=2)
        self.db.update('EVENTS', self.event['event_id'], {'booking_end_datetime': closing})
        self.connection.commit()
        bid = self.reserve()
        self.assertEqual(self.db.get('BOOKINGS', bid)['expires_at'], closing)

    def test_free_booking_is_confirmed_with_zero_amount(self):
        self.db.update('TICKET_TYPES', self.tier['ticket_type_id'], {'price': 0})
        self.connection.commit()
        bid = self.reserve()
        self.action('accept-policy', bid, {'agree': True})
        self.confirm(bid)
        self.assertEqual(Service(self.db).payments(bid)[0]['amount'], 0)
        self.assertEqual(self.db.get('BOOKINGS', bid)['booking_status'], 'CONFIRMED')
