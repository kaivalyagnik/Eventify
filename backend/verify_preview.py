from config import load_settings
from store import Store, dump
from service import Service
from screens import Screens
import oracledb

def verify(db):
    summary=db.one('SELECT * FROM AUDIT_LOGS WHERE action_type=:a',a='PREVIEW_DATA_V1')['new_values']
    guest=Screens(Service(db)).screen('discover')
    print('Discover:',len(guest['cards']),'events;',len(guest['cities'])-1,'cities')
    checked=0
    for who,names in [('maya',['saved','waitlists','bookings','profile','notifications']),('nisha',['organizer','venues']),('rohan',['organizer','profile']),('aditi',['organizer','profile'])]:
        user=db.get('USERS',summary['users'][who])
        for name in names:
            dump(Screens(Service(db,user)).screen(name)); checked+=1
    admin=db.get('USERS',summary['admin_id'])
    for name in ['admin','admin-users','admin-organizers','admin-events','admin-bookings','admin-payments','admin-refunds','admin-discounts','admin-categories','audit']:
        dump(Screens(Service(db,admin)).screen(name));checked+=1
    for eid in summary['events'].values():
        dump(Screens(Service(db,admin)).screen('event',eid));checked+=1
    for b in db.rows("SELECT * FROM BOOKINGS WHERE booking_reference LIKE 'PV1-%'"):
        dump(Screens(Service(db,admin)).screen('booking',b['booking_id']));checked+=1
        if any(p['payment_status']=='SUCCESS' for p in Service(db).payments(b['booking_id'])):
            dump(Screens(Service(db,admin)).screen('receipt',b['booking_id']));checked+=1
        for t in Service(db).tickets(b['booking_id']):
            if t['ticket_status'] in ('VALID','USED'):
                dump(Screens(Service(db,admin)).screen('pass',t['ticket_id']));checked+=1
    for key in ['design','today','draft','review']:
        nisha=db.get('USERS',summary['users']['nisha'])
        for name in ['manage','inventory','team','checkin','event-editor']:
            dump(Screens(Service(db,nisha)).screen(name,summary['events'][key]));checked+=1
        for tier in Service(db).types(summary['events'][key]):
            dump(Screens(Service(db,nisha)).screen('tier-editor',tier['ticket_type_id'],{'event_id':str(summary['events'][key])}));checked+=1
    print('PASS:',checked,'populated screen documents rendered against live Oracle.')

if __name__=='__main__':
    v=load_settings()
    with oracledb.connect(user=v['ORACLE_USER'],password=v['ORACLE_PASSWORD'],dsn=v['ORACLE_DSN'],tcp_connect_timeout=5) as c:
        c.call_timeout=15000
        verify(Store(c))
