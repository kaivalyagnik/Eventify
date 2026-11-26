import unittest
from datetime import datetime
from seed_preview import seed, MARKER
from store import Store, dump
from service import Service
from screens import Screens
from tests.fake_oracle import TestConnection

class PreviewSeedTests(unittest.TestCase):
    def setUp(self):
        self.connection=TestConnection()
        self.db=Store(self.connection)
        for name in ('Conferences','Music','Sports','Seminars','Workshops'):
            self.db.insert('CATEGORIES',dict(parent_category_id=None,category_name=name,description=None,is_active=1))

    def tearDown(self): self.connection.raw.close()

    def test_seed_is_consistent_idempotent_and_screens_render(self):
        summary,changed=seed(self.db,'PreviewTestPassword!123')
        self.assertTrue(changed)
        self.connection.commit()
        before={table:len(self.db.all(table)) for table in summary['counts']}
        again,changed=seed(self.db,'NeverReplaceExistingPassword!')
        self.assertFalse(changed)
        self.assertEqual(summary,again)
        self.assertEqual(before,{table:len(self.db.all(table)) for table in summary['counts']})
        guest=Screens(Service(self.db)).screen('discover')
        self.assertEqual(len(guest['cities']),11)
        self.assertGreaterEqual(len(guest['cards']),10)
        maya=self.db.get('USERS',summary['users']['maya'])
        nisha=self.db.get('USERS',summary['users']['nisha'])
        admin=self.db.get('USERS',summary['admin_id'])
        for name in ('saved','waitlists','bookings','profile','notifications'):
            self.assertTrue(Screens(Service(self.db,maya)).screen(name))
        for key,eid in summary['events'].items():
            dump(Screens(Service(self.db,admin)).screen('event',eid))
        for b in self.db.all('BOOKINGS'):
            dump(Screens(Service(self.db,admin)).screen('booking',b['booking_id']))
        for name in ('organizer','venues'):
            dump(Screens(Service(self.db,nisha)).screen(name))
        for name in ('manage','inventory','team','checkin'):
            dump(Screens(Service(self.db,nisha)).screen(name,summary['events']['design']))
        for name in ('admin','admin-users','admin-organizers','admin-events','admin-bookings','admin-payments','admin-refunds','admin-discounts','admin-categories','audit'):
            dump(Screens(Service(self.db,admin)).screen(name))
        for refund in self.db.all('REFUNDS'):
            basis=self.db.get('REFUND_BASIS',refund['refund_id'])
            self.assertEqual(refund['refund_amount'],basis['paid_share']*basis['percentage']/100)
        self.assertEqual(Service(self.db).available(self.db.one('SELECT ticket_type_id FROM TICKET_TYPES WHERE event_id=:e AND ticket_type_name=:n',e=summary['events']['music'],n='General admission')['ticket_type_id']),0)
        Service(self.db).settle_payments()
        Service(self.db).settle_refunds()
        Service(self.db).advance_waitlists()
        self.connection.commit()

    def test_existing_preview_email_is_not_overwritten(self):
        self.db.insert('USERS',dict(full_name='Existing user',email='maya@preview.eventify.test',phone_number=None,password_hash='existing',account_status='ACTIVE',created_at=datetime(2020,1,1),updated_at=datetime(2020,1,1)))
        with self.assertRaises(ValueError): seed(self.db,'PreviewTestPassword!123')
        self.assertEqual(self.db.one('SELECT password_hash FROM USERS WHERE email=:e',e='maya@preview.eventify.test')['password_hash'],'existing')

class OracleJsonTests(unittest.TestCase):
    def test_already_decoded_json_and_text_json(self):
        class Cursor:
            description=[('PREFERENCES',),('OLD_VALUES',),('NEW_VALUES',)]
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def execute(self,*args): pass
            def __iter__(self): return iter([({'reminders':True},'{"is_active":1}',{'is_active':0})])
        class Connection:
            def cursor(self): return Cursor()
        row=Store(Connection()).one('SELECT preferences,old_values,new_values FROM example')
        self.assertEqual(row,{'preferences':{'reminders':True},'old_values':{'is_active':1},'new_values':{'is_active':0}})
