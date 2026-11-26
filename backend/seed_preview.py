import json
import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import oracledb
from werkzeug.security import generate_password_hash
from config import load_settings
from store import Store, dump
from rules import now, shift_months, POLICY, refund_rate, refund_amount
from schema_check import inspect_schema

MARKER = 'PREVIEW_DATA_V1'

def seed(db, password):
    previous = db.one('SELECT * FROM AUDIT_LOGS WHERE action_type=:a', a=MARKER)
    if previous:
        return previous['new_values'], False
    clock = now().replace(microsecond=0)
    created = clock-timedelta(days=210)
    counts = {}
    def add(table, **values):
        row = db.insert(table, values)
        counts[table] = counts.get(table, 0)+1
        return row
    accounts = {}
    def user(key, name, organization=None, verification='VERIFIED'):
        email = key+'@preview.eventify.test'
        if db.one('SELECT user_id FROM USERS WHERE email=:e', e=email):
            raise ValueError('Preview email already exists without the seed marker; refusing to overwrite it.')
        row = add('USERS', full_name=name, email=email, phone_number=None, password_hash=generate_password_hash(password, method='pbkdf2:sha256:600000'), account_status='ACTIVE', created_at=created, updated_at=created)
        add('ATTENDEES', attendee_id=row['user_id'], date_of_birth=datetime(1995,6,15), preferences={'reminders':True})
        if organization:
            add('ORGANIZERS', organizer_id=row['user_id'], organization_name=organization, organization_description='Community events, workshops and shared experiences.', verification_status=verification, verified_at=created if verification=='VERIFIED' else None)
        accounts[key] = row
        return row
    maya = user('maya','Maya Rao')
    arjun = user('arjun','Arjun Shah')
    nisha = user('nisha','Nisha Kapoor','Studio Collective')
    rohan = user('rohan','Rohan Mehta','City Experiences')
    aditi = user('aditi','Aditi Sharma','Creative Crew')
    pending_org = user('vikram','Vikram Kumar','Makers Circle','PENDING')
    existing_admin = db.one('SELECT u.* FROM USERS u JOIN ADMINS a ON a.admin_id=u.user_id WHERE u.account_status=:s ORDER BY u.user_id FETCH FIRST 1 ROW ONLY',s='ACTIVE')
    admin = existing_admin
    if not admin:
        admin = user('admin','Dev Iyer')
        add('ADMINS', admin_id=admin['user_id'], admin_level='SUPER_ADMIN', created_at=created)
    categories = {}
    for name in ('Conferences','Music','Sports','Seminars','Workshops'):
        row = next((c for c in db.all('CATEGORIES') if c['parent_category_id'] is None and c['is_active']==1 and c['category_name'].casefold().rstrip('s')==name.casefold().rstrip('s')),None)
        if row is None:
            raise ValueError('An active standard category is missing: '+name)
        categories[name] = row
    locations = [('Bengaluru','Karnataka','Studio Collective'),('Mumbai','Maharashtra','Harbour Arts Hall'),('Ahmedabad','Gujarat','Riverfront Pavilion'),('Vadodara','Gujarat','Culture House'),('Delhi','Delhi','Capital Convention Centre'),('Pune','Maharashtra','Greenfield Arena'),('Hyderabad','Telangana','Innovation Commons'),('Chennai','Tamil Nadu','Coastal Learning Studio'),('Jaipur','Rajasthan','Pink City Courtyard'),('Kolkata','West Bengal','Riverside Auditorium')]
    venues = {}
    for city,state,name in locations:
        venues[city] = add('VENUES', venue_name=name, address='12 Community Avenue', city=city, state=state, postal_code=None, latitude=None, longitude=None, capacity=300, contact_number=None, accessibility_info='Step-free entrance, accessible seating and accessible restrooms.')
    events = {}
    tiers = {}
    def event(key,title,city,category,days,owner=nisha,status='PUBLISHED'):
        start = clock+timedelta(days=days)
        opening = min(clock-timedelta(days=7),shift_months(start,-6 if category=='Conferences' else -2 if category in ('Music','Sports') else -1))
        closing = start-timedelta(hours=24)
        reviewed = status in ('PUBLISHED','ONGOING','COMPLETED','CANCELLED','POSTPONED','REJECTED')
        row = add('EVENTS', organizer_id=owner['user_id'], category_id=categories[category]['category_id'], venue_id=venues[city]['venue_id'], reviewed_by_admin_id=admin['user_id'] if reviewed else None, event_title=title, description='Join an engaging '+category.lower()+' experience in '+city+'. Meet the community, learn together and enjoy a thoughtfully planned programme.', event_image_url=None, start_datetime=start, end_datetime=start+timedelta(hours=4), booking_start_datetime=opening, booking_end_datetime=closing, event_status=status, cancellation_reason='Venue unavailable; all paid tickets refunded.' if status=='CANCELLED' else None, rejection_reason='Please clarify the programme and accessibility arrangements.' if status=='REJECTED' else None, reviewed_at=opening if reviewed else None, created_at=opening-timedelta(days=2), updated_at=clock)
        events[key] = row
        price = Decimal('1499') if category=='Workshops' else Decimal('799') if category=='Music' else Decimal('499') if category=='Sports' else Decimal('999')
        tiers[key] = []
        for name,cost,quantity in [('General admission',price,100),('Student pass',max(Decimal('199'),price-300),40)]:
            tiers[key].append(add('TICKET_TYPES', event_id=row['event_id'], ticket_type_name=name, description='Admission to the full programme.' if name=='General admission' else 'Valid student ID required.', price=cost, total_quantity=quantity, max_per_booking=4, sales_start_datetime=opening, sales_end_datetime=closing, is_active=1))
        db.audit(admin['user_id'] if reviewed else owner['user_id'],'EVENT_PUBLISHED' if status=='PUBLISHED' else 'EVENT_CREATED','EVENTS',row['event_id'],None,{'event_title':title,'event_status':status})
        return row
    event('design','Design Futures Workshop','Bengaluru','Workshops',35)
    event('music','Indie Nights Live','Mumbai','Music',45,rohan)
    event('craft','Culture and Craft Weekend','Ahmedabad','Workshops',40)
    event('photo','Street Photography Walk','Vadodara','Workshops',32)
    event('conference','India Innovation Conference','Delhi','Conferences',140,rohan)
    event('run','City Sunrise Run','Pune','Sports',38,rohan)
    event('startup','Startup Conversations','Hyderabad','Seminars',24)
    event('pottery','Clay and Creativity','Chennai','Workshops',28)
    event('heritage','Heritage Stories','Jaipur','Seminars',22,rohan)
    event('jazz','Riverside Jazz Evening','Kolkata','Music',50,rohan)
    event('refund','Creative Leadership Forum','Delhi','Seminars',5)
    event('past','Creative Conversations','Bengaluru','Seminars',-10,status='COMPLETED')
    event('today','Community Design Day','Bengaluru','Workshops',0,status='ONGOING')
    event('draft','Weekend Makers Lab','Ahmedabad','Workshops',65,status='DRAFT')
    event('review','Bengaluru Makers Challenge','Bengaluru','Workshops',60,status='PENDING_APPROVAL')
    event('rejected','Creative Business Meetup','Pune','Seminars',55,status='REJECTED')
    event('cancelled','Acoustic Courtyard Sessions','Jaipur','Music',42,rohan,'CANCELLED')
    event('postponed','Future Cities Summit','Hyderabad','Conferences',150,rohan,'POSTPONED')
    offers = {}
    for code,key,kind,value,active in [('EARLY10','design','PERCENT',10,1),('TEAM150','design','FIXED',150,1),('MUSIC10','music','PERCENT',10,1),('RUN50','run','FIXED',50,1),('EXPIRED15','craft','PERCENT',15,1),('PAUSED20','photo','PERCENT',20,0),('REVIEW25','conference','PERCENT',25,0)]:
        e=events[key]
        offers[code]=add('DISCOUNT_CODES',event_id=e['event_id'],created_by_organizer_id=e['organizer_id'],code=code,discount_type=kind,discount_value=value,minimum_booking_amount=tiers[key][1]['price'],maximum_discount_amount=500 if kind=='PERCENT' else None,usage_limit=50,usage_count=0,valid_from=clock-timedelta(days=6),valid_until=clock-timedelta(days=1) if code=='EXPIRED15' else e['booking_end_datetime'],is_active=active)
        db.audit(e['organizer_id'],'DISCOUNT_CREATED','DISCOUNT_CODES',offers[code]['discount_code_id'],None,{'code':code,'discount_value':value,'is_active':active})
    restricted=offers['REVIEW25']
    add('DISCOUNT_CONTROLS',discount_code_id=restricted['discount_code_id'],admin_id=admin['user_id'],restricted=1,reason='Offer wording needs clarification before it can be reactivated.',updated_at=clock)
    db.audit(admin['user_id'],'DISCOUNT_ADMIN_DECISION','DISCOUNT_CODES',restricted['discount_code_id'],{'is_active':1},{'is_active':0,'reason':'Offer wording needs clarification.'})
    bookings = {}
    def booking(key,event_key,person=maya,quantity=1,status='CONFIRMED',ticket_status='VALID',discount=None):
        e=events[event_key]; tier=tiers[event_key][0]
        booked=min(clock-timedelta(days=2),e['booking_end_datetime']-timedelta(days=2))
        amount=tier['price']*quantity
        reduction=(amount*Decimal('0.10')).quantize(Decimal('.01')) if discount else Decimal('0')
        pending=status=='PENDING_PAYMENT'
        b=add('BOOKINGS',attendee_id=person['user_id'],event_id=e['event_id'],discount_code_id=discount['discount_code_id'] if discount else None,booking_reference='PV1-'+key,booking_datetime=clock if pending else booked,booking_status=status,subtotal_amount=amount,discount_amount=reduction,platform_fee=0,tax_amount=0,currency='INR',expires_at=clock+timedelta(minutes=15) if pending else None)
        add('BOOKING_TERMS',booking_id=b['booking_id'],accepted_at=clock if pending else booked,policy_version=POLICY,event_start=e['start_datetime'])
        paid=status not in ('PENDING_PAYMENT','FAILED','EXPIRED')
        ts=[]
        for i in range(quantity):
            t=add('TICKETS',booking_id=b['booking_id'],ticket_type_id=tier['ticket_type_id'],ticket_code='PV1-'+key+'-'+str(i+1),qr_token=secrets.token_urlsafe(32) if paid else None,ticket_price=tier['price'],ticket_status=ticket_status,issued_at=booked if paid else None,cancelled_at=clock if ticket_status in ('CANCELLED','REFUNDED') else None)
            add('TICKET_HOLDERS',ticket_id=t['ticket_id'],full_name=person['full_name'] if i==0 else 'Arjun Shah',email=person['email'] if i==0 else arjun['email'],paid_share=(amount-reduction)/quantity if paid else 0)
            ts.append(t)
            if ticket_status=='USED':
                checked=e['start_datetime']+timedelta(minutes=5) if event_key!='today' else clock
                add('CHECKINS',ticket_id=t['ticket_id'],checked_in_by=nisha['user_id'],checkin_datetime=checked,checkin_status='SUCCESS',checkin_location='Main entrance',notes=None)
        payment=None
        if paid or status=='FAILED':
            payment=add('PAYMENTS',booking_id=b['booking_id'],payment_reference='PV1-PAY-'+key,payment_gateway='TEST_ONLY',gateway_transaction_id='PV1-TXN-'+key if paid else None,amount=amount-reduction,currency='INR',payment_method='TEST',payment_status='SUCCESS' if paid else 'FAILED',initiated_at=booked,completed_at=booked+timedelta(seconds=2),failure_reason=None if paid else 'Test payment declined. No money moved.')
            add('PAYMENT_REQUESTS',payment_id=payment['payment_id'],request_key='PV1-REQUEST-'+key,expected_result='SUCCESS' if paid else 'FAILED',resolve_at=booked+timedelta(seconds=2))
        if discount:
            discount['usage_count']+=1
            db.update('DISCOUNT_CODES',discount['discount_code_id'],{'usage_count':discount['usage_count']})
        bookings[key]=(b,ts,payment)
        db.audit(person['user_id'],'BOOKING_CREATED','BOOKINGS',b['booking_id'],None,{'booking_reference':b['booking_reference'],'booking_status':status})
        return b,ts,payment
    booking('DESIGN','design',quantity=2,discount=offers['EARLY10'])
    booking('RUN','run')
    booking('PAST','past',ticket_status='USED')
    booking('TODAY','today')
    booking('ARRIVED','today',arjun,ticket_status='USED')
    booking('SOLDOUT','music',arjun,quantity=2)
    db.update('TICKET_TYPES',tiers['music'][0]['ticket_type_id'],{'total_quantity':2,'max_per_booking':2})
    db.update('TICKET_TYPES',tiers['music'][1]['ticket_type_id'],{'is_active':0})
    booking('CHECKOUT','pottery',status='PENDING_PAYMENT',ticket_status='RESERVED')
    booking('DECLINED','heritage',status='FAILED',ticket_status='EXPIRED')
    for key,status in [('REFUND-PENDING','PENDING'),('REFUND-REVIEW','UNDER_REVIEW'),('REFUND-FAILED','FAILED'),('REFUND-DONE','COMPLETED'),('REFUND-REJECTED','REJECTED')]:
        completed=status=='COMPLETED'
        b,ts,p=booking(key,'refund',status='REFUNDED' if completed else 'CANCELLED',ticket_status='REFUNDED' if completed else 'CANCELLED')
        rate=refund_rate(events['refund']['start_datetime'],clock)
        r=add('REFUNDS',payment_id=p['payment_id'],ticket_id=ts[0]['ticket_id'],initiated_by_admin_id=admin['user_id'] if status!='PENDING' else None,refund_reference='PV1-'+key,idempotency_key='ticket-'+str(ts[0]['ticket_id']),refund_amount=refund_amount(ts[0]['ticket_price'],rate),refund_reason='Plans changed before the event.',refund_status=status,gateway_refund_id='PV1-REFUND-DONE' if completed else None,attempt_count=1 if status in ('COMPLETED','FAILED') else 0,initiated_at=clock-timedelta(minutes=10),completed_at=clock if completed else None,failure_reason='Test processing failed; retry is available.' if status=='FAILED' else 'Awaiting supporting information.' if status=='UNDER_REVIEW' else 'Duplicate supporting request rejected.' if status=='REJECTED' else None)
        add('REFUND_BASIS',refund_id=r['refund_id'],requested_at=clock,event_start=events['refund']['start_datetime'],paid_share=ts[0]['ticket_price'],percentage=rate,policy_version=POLICY,automatic=0)
    b,ts,p=booking('CANCELLED-EVENT','cancelled',status='REFUNDED',ticket_status='REFUNDED')
    r=add('REFUNDS',payment_id=p['payment_id'],ticket_id=ts[0]['ticket_id'],initiated_by_admin_id=None,refund_reference='PV1-CANCELLED-EVENT',idempotency_key='ticket-'+str(ts[0]['ticket_id']),refund_amount=ts[0]['ticket_price'],refund_reason='Event cancelled by organizer.',refund_status='COMPLETED',gateway_refund_id='PV1-CANCELLED-REFUND',attempt_count=1,initiated_at=clock-timedelta(minutes=10),completed_at=clock,failure_reason=None)
    add('REFUND_BASIS',refund_id=r['refund_id'],requested_at=clock,event_start=events['cancelled']['start_datetime'],paid_share=ts[0]['ticket_price'],percentage=100,policy_version=POLICY,automatic=1)
    for key,state in [('music','WAITING'),('craft','OFFERED'),('design','FULFILLED'),('photo','EXPIRED')]:
        offered=state!='WAITING'
        w=add('WAITLISTS',attendee_id=maya['user_id'],guest_email=None,ticket_type_id=tiers[key][0]['ticket_type_id'],quantity_requested=2 if state=='FULFILLED' else 1,joined_at=clock-timedelta(days=3),waitlist_status=state,offered_at=clock-timedelta(days=2) if state=='FULFILLED' else clock-timedelta(hours=2) if offered else None,offer_expires_at=clock+timedelta(minutes=30) if state=='OFFERED' else clock-timedelta(hours=1) if offered else None,fulfilled_at=clock-timedelta(days=2)+timedelta(minutes=5) if state=='FULFILLED' else None)
        if state=='FULFILLED': add('WAITLIST_CLAIMS',waitlist_id=w['waitlist_id'],booking_id=bookings['DESIGN'][0]['booking_id'])
    for key in ('craft','photo','conference','run'):
        add('WISHLISTS',attendee_id=maya['user_id'],event_id=events[key]['event_id'],added_at=clock-timedelta(days=1))
    add('REVIEWS',attendee_id=maya['user_id'],event_id=events['past']['event_id'],rating=5,review_title='Inspiring conversations, lovely people',review_text='The practical examples and thoughtful discussions made this a memorable afternoon.',created_at=events['past']['end_datetime']+timedelta(hours=1),updated_at=events['past']['end_datetime']+timedelta(hours=1))
    for key,person,state,permissions in [('design',rohan,'ACCEPTED',{'edit':True,'tickets':True,'checkin':True,'team':False}),('design',aditi,'PENDING',{'edit':False,'tickets':False,'checkin':True,'team':False}),('today',aditi,'ACCEPTED',{'edit':True,'tickets':False,'checkin':True,'team':False})]:
        add('CO_ORGANIZERS',event_id=events[key]['event_id'],organizer_id=person['user_id'],assigned_by=nisha['user_id'],assigned_role='Event manager' if person==rohan else 'Check-in staff',permissions=permissions,assigned_at=clock-timedelta(days=2),invitation_status=state)
    for person,key,title,message in [(maya,'design','Your tickets are confirmed','Your Design Futures Workshop tickets are ready.'),(maya,'craft','A spot is waiting for you','Claim your waitlist offer before it expires.'),(maya,'run','Plan your arrival','Please arrive 30 minutes before the event.'),(maya,'past','Thank you for joining us','Your review helps the community find great events.'),(nisha,'review','Event awaiting review','Your event has been submitted for approval.'),(aditi,'design','Team invitation','Studio Collective has invited you to help with check-in.'),(pending_org,'draft','Verification pending','Your organization is awaiting administrator verification.')]:
        add('NOTIFICATIONS',user_id=person['user_id'],event_id=events[key]['event_id'],notification_type='UPDATE',title=title,message=message,channel='IN_APP',delivery_status='DELIVERED',created_at=clock,sent_at=clock,read_at=None)
    summary={'counts':counts,'events':{key:e['event_id'] for key,e in events.items()},'users':{key:u['user_id'] for key,u in accounts.items()},'admin_id':admin['user_id'],'admin_email':admin['email'],'existing_admin':bool(existing_admin),'created_at':clock.isoformat()}
    db.audit(None,MARKER,'SEED',0,None,summary)
    return summary, True

def main():
    values=load_settings()
    with oracledb.connect(user=values['ORACLE_USER'],password=values['ORACLE_PASSWORD'],dsn=values['ORACLE_DSN'],tcp_connect_timeout=5) as con:
        con.call_timeout=30000
        issues=inspect_schema(con)
        if issues: raise RuntimeError('Schema checks failed. Run check_connection.py first.')
        db=Store(con)
        if not db.one('SELECT lock_id FROM APP_LOCK WHERE lock_id=1 FOR UPDATE WAIT 10'):
            raise RuntimeError('Application lock missing.')
        password='Ev!'+secrets.token_urlsafe(15)
        try:
            summary,changed=seed(db,password)
            if changed:
                access=Path(__file__).with_name('PREVIEW_ACCESS.local.md')
                if access.exists(): raise RuntimeError('Access file already exists; inspect it before retrying to avoid overwriting credentials.')
                lines=['# Local Eventify preview accounts','','Password for the newly created preview accounts: `'+password+'`','','| Email | Login section |','|---|---|']
                for key in summary['users']:
                    lines.append('| '+key+'@preview.eventify.test | '+('Admin login' if key=='admin' else 'Login')+' |')
                lines.extend(['','Main attendee: Maya. Main organizer: Nisha. Second organizer: Rohan. Team member: Aditi. Pending organizer: Vikram.','', 'Existing administrator: '+summary['admin_email']+'. Its password was not changed.' if summary['existing_admin'] else 'Use the preview admin account above.', '', 'These accounts and records are for local previews. No email is sent and all payments/refunds are test records. Dates are relative to the first seed run; normal expiry and worker processing continue.'])
                access.write_text('\n'.join(lines),encoding='utf-8')
            con.commit()
            print('Created preview dataset.' if changed else 'Preview dataset already exists; nothing duplicated or reset.')
            print(json.dumps(summary['counts'],sort_keys=True))
        except Exception:
            con.rollback()
            raise

if __name__=='__main__': main()
