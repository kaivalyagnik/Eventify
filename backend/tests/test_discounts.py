import unittest
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
import tests.test_system as fixtures
from service import Service
from rules import now


class DiscountTests(unittest.TestCase):
    register = fixtures.ApiTest.register
    action = fixtures.ApiTest.action
    reserve = fixtures.ApiTest.reserve

    def setUp(self):
        fixtures.ApiTest.setUp(self)
        self.clock = now()
        self.time_patch = patch('service.now', return_value=self.clock)
        self.time_patch.start()

    def tearDown(self):
        self.time_patch.stop()
        self.connection.raw.close()

    def data(self, **changes):
        return {'event_id': self.event['event_id'], 'code': 'SAVE10',
                'discount_type': 'PERCENT', 'discount_value': '10',
                'minimum_booking_amount': '100', 'maximum_discount_amount': None,
                'usage_limit': 2, 'valid_from': self.clock.isoformat() + 'Z',
                'valid_until': (self.clock + timedelta(days=2)).isoformat() + 'Z',
                'global_offer': False, 'is_active': True, **changes}

    def offer(self, **changes):
        data = self.data(**changes)
        self.action('save-discount', data=data, token=self.orgtoken)
        return self.db.one('SELECT * FROM DISCOUNT_CODES WHERE code=:c', c=data['code'].strip().upper())

    def edit(self, offer, status=200, **changes):
        self.action('save-discount', offer['discount_code_id'], self.data(**changes), self.orgtoken, status)

    def test_amount_date_and_boolean_limits(self):
        for changes in [dict(discount_value='100.01'), dict(discount_value='0'),
                        dict(discount_value='NaN'), dict(minimum_booking_amount='99.99'),
                        dict(maximum_discount_amount='0'), dict(usage_limit='1.5'),
                        dict(usage_limit='10000000000'), dict(is_active='false'),
                        dict(global_offer='false'), dict(discount_value='1.001'),
                        dict(valid_from=(self.clock-timedelta(seconds=1)).isoformat()+'Z'),
                        dict(valid_until=(self.event['booking_end_datetime']+timedelta(seconds=1)).isoformat()+'Z')]:
            with self.subTest(changes=changes):
                self.action('save-discount', data=self.data(**changes), token=self.orgtoken, status=400)
        self.assertEqual(self.db.all('DISCOUNT_CODES'), [])
        offer = self.offer(discount_type='FIXED', discount_value='9999999999.99')
        bid = self.reserve()
        self.action('apply-discount', bid, {'code': ' save10 '})
        self.assertEqual(self.db.get('BOOKINGS', bid)['discount_amount'], 100)

    def test_percentage_cap_remove_and_snapshot(self):
        offer = self.offer(discount_value='33.33', maximum_discount_amount='25')
        bid = self.reserve(2)
        self.action('apply-discount', bid, {'code': 'SAVE10'})
        self.assertEqual(self.db.get('BOOKINGS', bid)['discount_amount'], 25)
        self.edit(offer, discount_value='5')
        self.action('apply-discount', bid, {'code': 'SAVE10'})
        self.assertEqual(self.db.get('BOOKINGS', bid)['discount_amount'], 25)
        self.action('apply-discount', bid, {'code': ''})
        self.assertIsNone(self.db.get('BOOKINGS', bid)['discount_code_id'])
        self.action('apply-discount', bid, {'code': 'SAVE10'})
        self.assertEqual(self.db.get('BOOKINGS', bid)['discount_amount'], 10)

    def test_single_remaining_use_reserved_released_and_consumed_once(self):
        offer = self.offer(usage_limit=1)
        first = self.reserve()
        second = self.reserve(token=self.other_token)
        self.action('apply-discount', first, {'code': 'SAVE10'})
        self.action('apply-discount', second, {'code': 'SAVE10'}, self.other_token, status=400)
        self.action('apply-discount', first, {'code': ''})
        self.action('apply-discount', second, {'code': 'SAVE10'}, self.other_token)
        self.action('accept-policy', second, {'agree': True}, self.other_token)
        for _ in range(2):
            self.action('confirm-booking', second, {'request_key': 'once'}, self.other_token)
        self.assertEqual(self.db.get('DISCOUNT_CODES', offer['discount_code_id'])['usage_count'], 1)
        self.action('apply-discount', first, {'code': 'SAVE10'}, status=400)

    def test_processing_reservation_counts_after_expiry_until_settlement(self):
        offer = self.offer(usage_limit=1)
        bid = self.reserve()
        self.action('apply-discount', bid, {'code': 'SAVE10'})
        self.action('accept-policy', bid, {'agree': True})
        self.action('test-payment', bid, {'request_key': 'processing', 'result': 'Awaiting confirmation'})
        with patch('service.now', return_value=self.clock+timedelta(minutes=16)):
            self.assertEqual(Service(self.db).discount_reservations(offer['discount_code_id']), 1)

    def test_scope_cannot_change_after_attachment(self):
        offer = self.offer()
        bid = self.reserve()
        self.action('apply-discount', bid, {'code': 'SAVE10'})
        self.edit(offer, status=400, global_offer=True)
        self.action('cancel-unpaid', bid)
        self.edit(offer, status=400, global_offer=True)
        self.assertEqual(self.db.get('DISCOUNT_CODES', offer['discount_code_id'])['event_id'], self.event['event_id'])

    def test_ownership_unknown_id_and_account_isolation(self):
        offer = self.offer()
        self.action('save-discount', 999, self.data(), self.orgtoken, status=404)
        self.action('save-discount', offer['discount_code_id'], self.data(), self.other_token, status=403)
        self.action('remove-discount', offer['discount_code_id'], token=self.other_token, status=403)
        bid = self.reserve()
        self.action('apply-discount', bid, {'code': 'SAVE10'}, self.other_token, status=403)

    def test_admin_restriction_and_reserved_amount(self):
        offer = self.offer()
        bid = self.reserve()
        self.action('apply-discount', bid, {'code': 'SAVE10'})
        self.action('moderate-discount', offer['discount_code_id'], {'decision': 'Deactivate', 'reason': ''}, self.admin_token, status=400)
        self.action('moderate-discount', offer['discount_code_id'], {'decision': 'Deactivate', 'reason': 'Incorrect offer terms'}, self.admin_token)
        self.edit(offer, status=400)
        self.action('accept-policy', bid, {'agree': True})
        self.action('confirm-booking', bid, {'request_key': 'honor'})
        self.assertEqual(Service(self.db).payments(bid)[0]['amount'], Decimal('90'))
        self.action('moderate-discount', offer['discount_code_id'], {'decision': 'Remove restriction', 'reason': 'Terms checked'}, self.admin_token)
        self.assertEqual(self.db.get('DISCOUNT_CODES', offer['discount_code_id'])['is_active'], 0)
        self.edit(offer)

    def test_organizer_removal_keeps_history_and_blocks_new_application(self):
        offer = self.offer()
        bid = self.reserve()
        self.action('remove-discount', offer['discount_code_id'], token=self.orgtoken)
        self.action('apply-discount', bid, {'code': 'SAVE10'}, status=400)
        self.assertIsNotNone(self.db.get('DISCOUNT_CODES', offer['discount_code_id']))
        logs = self.db.rows("SELECT * FROM AUDIT_LOGS WHERE entity_type='DISCOUNT_CODES' AND entity_id=:i", i=offer['discount_code_id'])
        self.assertEqual(logs[-1]['actor_user_id'], self.organizer['user_id'])
        self.assertEqual(logs[-1]['old_values']['is_active'], 1)
        self.assertEqual(logs[-1]['new_values']['is_active'], 0)

    def test_applied_offer_display_and_remove_button(self):
        self.offer()
        bid = self.reserve()
        self.action('accept-policy', bid, {'agree': True})
        header = {'Authorization': 'Bearer '+self.token}
        before = self.client.get('/api/screens/booking', query_string={'id': bid}, headers=header).json
        self.assertTrue(any(a.get('label')=='Apply discount code' for c in before['cards'] for a in c['actions']))
        self.action('apply-discount', bid, {'code': 'SAVE10'})
        after = self.client.get('/api/screens/booking', query_string={'id': bid}, headers=header).json
        self.assertTrue(any(c['title']=='Applied discount: SAVE10' for c in after['cards']))
        self.assertTrue(any(a['label']=='Remove discount' for a in after['actions']))
        self.assertFalse(any(a.get('label')=='Apply discount code' for c in after['cards'] for a in c['actions']))

    def test_usage_limit_cannot_undercut_reserved_redemptions(self):
        offer = self.offer()
        for token in [self.token, self.other_token]:
            bid = self.reserve(token=token)
            self.action('apply-discount', bid, {'code': 'SAVE10'}, token)
        self.edit(offer, usage_limit=1, status=400)

    def test_validity_boundaries(self):
        offer = self.offer()
        bid = self.reserve()
        service = Service(self.db)
        booking = self.db.get('BOOKINGS', bid)
        with patch('service.now', return_value=offer['valid_from']-timedelta(microseconds=1)):
            self.assertFalse(service.discount_eligible(offer, booking))
        with patch('service.now', return_value=offer['valid_from']):
            self.assertTrue(service.discount_eligible(offer, booking))
        with patch('service.now', return_value=offer['valid_until']):
            self.assertFalse(service.discount_eligible(offer, booking))

    def test_event_and_organization_scope(self):
        offer = self.offer()
        service = Service(self.db)
        other_event = {**self.event, 'event_id': self.event['event_id']+1}
        self.assertFalse(service.discount_scope(offer, other_event))
        self.edit(offer, global_offer=True)
        global_offer = self.db.get('DISCOUNT_CODES', offer['discount_code_id'])
        self.assertTrue(service.discount_scope(global_offer, other_event))
        self.assertFalse(service.discount_scope(global_offer, {**other_event, 'organizer_id': self.other['user_id']}))

    def test_expired_reservation_releases_discount_use(self):
        offer = self.offer(usage_limit=1)
        bid = self.reserve()
        self.action('apply-discount', bid, {'code': 'SAVE10'})
        with patch('service.now', return_value=self.clock+timedelta(minutes=16)):
            Service(self.db).expire()
            self.assertEqual(Service(self.db).discount_reservations(offer['discount_code_id']), 0)
        self.assertEqual(self.db.get('DISCOUNT_CODES', offer['discount_code_id'])['usage_count'], 0)
