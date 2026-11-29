import re
from datetime import datetime, timedelta
from decimal import Decimal
from rules import *
from store import serial

REFUND_POLICY = (
    ('When the ticket is cancelled', 'Refund'),
    ('7 days or more before the event', '100%'),
    ('3 days to less than 7 days before the event', '75%'),
    ('24 hours to less than 3 days before the event', '50%'),
    ('Less than 24 hours before the event', 'No refund'),
    ('Organizer cancels the event', '100% for remaining valid tickets'),
    ('Attendee cancels a valid ticket after the organizer postpones the event',
     'Automatic refund of 100% of the ticket amount paid if payment was made before the schedule change'),
)
HOSTING_POLICY = (
    ('Event category', 'Minimum lead time', 'Recommended lead time'),
    ('Conferences', '3 months', '6 months'),
    ('Music and sports', '1 month', '2 months'),
    ('Seminars', '14 days', '1 month'),
    ('Workshops', '21 days', '1 month'),
)
HOSTING_NOTE = 'Bookings close 24 hours before the event. New dates must not be in the past. Times are shown in IST.'
DISCOUNT_POLICY = (
    ('Item', 'Rule'),
    ('Amounts', 'Up to 2 decimal places and a maximum of INR 9,999,999,999.99.'),
    ('Usage limit', 'Use a whole number.'),
    ('Offer dates', 'New dates must not be in the past. Event-specific offers must fit the booking window.'),
    ('Offer scope', 'The scope cannot change once the offer is attached to a booking.'),
    ('Removing an offer', 'Discounts already reserved are kept.'),
)
REFUND_REVIEW_POLICY = (
    ('Item', 'Rule'),
    ('Refund amount', 'Fixed at the time of cancellation.'),
    ('Review decisions', 'Record a reason for every decision.'),
    ('Inconsistent records', 'Escalated for reconciliation.'),
)

def display_text(value):
    result=str(value)
    for old,new in [('Test payment only; no money moved.',''),('No real money was charged.',''),('No real money is charged.',''),('No money moved.',''),('Test records only',''),('Test payment','Payment'),('Test refund','Refund'),('Test processing','Processing'),('TEST_ONLY','Local confirmation')]:
        result=re.sub(re.escape(old),new,result,flags=re.IGNORECASE)
    return result.strip()

def fmt(value):
    if value is None: return 'Not set'
    if isinstance(value,datetime): return (value+timedelta(hours=5,minutes=30)).strftime('%d/%m/%Y %H:%M')+' IST'
    if isinstance(value,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})',value):
        try: return datetime.fromisoformat(value.replace('Z','+00:00')).astimezone(IST).strftime('%d/%m/%Y %H:%M')+' IST'
        except ValueError: pass
    if isinstance(value,bool): return 'Yes' if value else 'No'
    if isinstance(value,dict): return '; '.join(k.replace('_',' ').title()+': '+fmt(v) for k,v in value.items())
    if isinstance(value,list): return ', '.join(fmt(v) for v in value)
    return display_text(value)

def f(key,label,kind='text',value=None,required=True,options=None):
    result=dict(key=key,label=label,type=kind,value=value,required=required)
    if options is not None: result['options']=[dict(value=str(k),label=str(v)) for k,v in options]
    return result

def choices(values): 
    return [(value,value) for value in values]

def nav(label,screen,ident=None,**args): 
    return dict(label=label,screen=screen,id=ident,args=args)

def act(label,command,ident=None,data=None): 
    return dict(label=label,command=command,id=ident,data=data or {})
def form(title,command,ident,fields,data=None,*,submit_label): 
    return dict(title=title,command=command,id=ident,fields=fields,data=data or {},submit_label=submit_label)
def card(title,subtitle='',rows=None,actions=None,**extra): 
    return dict(title=display_text(title),subtitle=display_text(subtitle),rows=[[display_text(k),display_text(v)] for k,v in (rows or [])],actions=actions or [],**extra)

def policy_card(title, table, note=''):
    return card(title, policy_table={'headers':table[0], 'rows':table[1:], 'note':note})

def field_label(key):
    return ' '.join('ID' if word == 'id' else word.capitalize() for word in key.split('_'))

def pairs(record, exclude=()):
    return [[field_label(k), fmt(v)] for k, v in record.items() if k not in exclude and k != 'password_hash']

def labeled_fields(record, *keys):
    return pairs({key: record[key] for key in keys})

class Screens:
    def __init__(self,service): self.s=service; self.db=service.db
    def event_image(self,event):
        custom=event.get('event_image_url')
        if custom and (custom.startswith(('https://','http://','/media/events/'))): return custom
        category=self.db.get('CATEGORIES',event['category_id'])
        name=category['category_name'].lower() if category else ''
        key=next((value for value in ('conferences','music','sports','seminars','workshops') if value.rstrip('s') in name),'conferences')
        return '/media/events/'+key+'.jpg'

    def screen(self,name,ident=None,args=None):
        args=args or {}; s=self.s; db=self.db; uid=s.uid
        result=dict(title=name.replace('-',' ').title(),cards=[],forms=[],actions=[])
        cards=result['cards']; forms=result['forms']; actions=result['actions']
        if name=='discover':
            result['title']='Discover events'; result['search']=True
            result['cities']=['All India']+[r['city'] for r in db.rows('SELECT DISTINCT city FROM VENUES ORDER BY city')]
            for e in db.rows("SELECT e.*,v.city,v.venue_name FROM EVENTS e JOIN VENUES v ON v.venue_id=e.venue_id WHERE e.event_status='PUBLISHED' AND e.end_datetime>:n ORDER BY e.start_datetime",n=now()):
                if args.get('city') not in (None,'','All India',e['city']): continue
                if str(args.get('query','')).casefold() not in (e['event_title']+' '+e['description']).casefold(): continue
                cards.append(card(e['event_title'],e['city']+' · '+fmt(e['start_datetime']),actions=[nav('View event','event',e['event_id'])],image=self.event_image(e)))
        elif name=='event':
            e=db.get('EVENTS',ident); require(e,'Event unavailable.',404)
            is_admin = s.is_admin()
            if e['event_status'] not in ('PUBLISHED','ONGOING','COMPLETED','CANCELLED') and not (
                e['event_status']=='POSTPONED' and e['reviewed_at']
            ):
                if not is_admin: s.event_access(ident)
            v=db.get('VENUES',e['venue_id']); result['title']=e['event_title']
            cards.append(card('Event details',e['description'],[['Status',e['event_status']],['Starts',fmt(e['start_datetime'])],['Ends',fmt(e['end_datetime'])],['Venue',v['venue_name']],['Address',v['address']+', '+v['city']],['Accessibility',v['accessibility_info'] or 'Contact organizer'],['Booking opens',fmt(e['booking_start_datetime'])],['Booking closes',fmt(e['booking_end_datetime'])]]+labeled_fields(e,'event_id'),image=self.event_image(e)))
            if e['event_status']=='POSTPONED':
                cards[0]['rows'] = [row for row in cards[0]['rows'] if row[0] not in ('Starts','Ends','Booking opens','Booking closes')]
                cards[0]['rows'].insert(1,['Schedule','New date pending'])
            cards.append(policy_card('Cancellation and refund policy',REFUND_POLICY,
                                     'Refunds are based on the amount paid per ticket after discounts.'))
            if not is_admin:
                saved = uid is not None and db.one(
                    'SELECT wishlist_id FROM WISHLISTS WHERE attendee_id=:u AND event_id=:e',
                    u=uid,e=ident,
                )
                actions.append(act('Remove from saved events' if saved else 'Save event','wishlist',ident))
            clock = now()
            tiers = [tier for tier in s.types(ident) if tier['is_active'] == 1]
            inventory = {tier['ticket_type_id']: s.available(tier['ticket_type_id']) for tier in tiers}
            on_sale = {
                tier['ticket_type_id']: inventory[tier['ticket_type_id']]
                for tier in s.bookable_tiers(e, tiers, clock)
            }
            can_join = s.waitlist_open(e, on_sale, clock)
            selections=[]
            for t in tiers:
                tid = t['ticket_type_id']
                available = inventory[tid]
                cards.append(card(t['ticket_type_name'],'INR '+str(t['price']),labeled_fields(t,'ticket_type_id')+[['Available',str(available)],['Maximum per booking',str(t['max_per_booking'])]]))
                if not is_admin and tid in on_sale and e['organizer_id']!=uid:
                    if available: selections.append(f('quantity_'+str(t['ticket_type_id']),t['ticket_type_name']+' quantity','number','0'))
                    if can_join:
                        forms.append(form('Join waitlist: '+t['ticket_type_name'],'waitlist',tid,[f('quantity','Quantity','number','1')], submit_label='Join waitlist'))
            if selections: forms.insert(0,form('Choose tickets','reserve',None,selections,{'event_id':ident}, submit_label='Reserve tickets'))
            if not is_admin and e['organizer_id']==uid: cards.append(card('Your hosted event','You may browse this event but cannot book its tickets or join its waitlist.'))
            for r in db.rows('SELECT r.*,u.full_name FROM REVIEWS r JOIN USERS u ON u.user_id=r.attendee_id WHERE r.event_id=:e ORDER BY r.created_at DESC',e=ident): cards.append(card(str(r['rating'])+'/5 · '+r['full_name'],(r['review_title'] or '')+'\n'+(r['review_text'] or '')))
        else:
            if name in ('bookings', 'saved', 'waitlists', 'review'):
                s.attendee_access()
            else:
                s.auth()
            if name=='bookings':
                for b in db.rows("SELECT * FROM BOOKINGS WHERE attendee_id=:u AND booking_status<>'EXPIRED' ORDER BY booking_datetime DESC",u=uid):
                    if b['booking_status']=='CANCELLED' and not any(p['payment_status']=='SUCCESS' for p in s.payments(b['booking_id'])): continue
                    cards.append(card(db.get('EVENTS',b['event_id'])['event_title'],b['booking_status'],
                                      labeled_fields(b,'booking_reference','booking_id','event_id'),
                                      [nav('View booking','booking',b['booking_id'])]))
            elif name=='booking':
                b=s.booking(ident,admin=True); e=db.get('EVENTS',b['event_id']); result['title']='Booking confirmed' if b['booking_status']=='CONFIRMED' else e['event_title']; owner=b['attendee_id']==uid and not s.is_admin()
                payments=s.payments(ident); pending=b['booking_status']=='PENDING_PAYMENT'; processing=any(p['payment_status']=='PROCESSING' for p in payments)
                if pending: result['poll']=True
                total=Decimal(str(b['subtotal_amount']))-Decimal(str(b['discount_amount']))+Decimal(str(b['platform_fee']))+Decimal(str(b['tax_amount']))
                cards.append(card('Booking details',b['booking_status'],
                                  labeled_fields(b,'booking_reference','booking_id','event_id')
                                  + [['Subtotal','INR '+str(b['subtotal_amount'])],['Discount','INR '+str(b['discount_amount'])],['Platform fee','INR '+str(b['platform_fee'])],['Tax','INR '+str(b['tax_amount'])],['Total','INR '+str(total)],['Reservation expires',fmt(b['expires_at'])]]))
                if pending and owner and not processing and b['expires_at']>now():
                    actions.append(act('Cancel booking','cancel-unpaid',ident))
                    terms=db.get('BOOKING_TERMS',ident)
                    if not terms or terms['event_start']!=e['start_datetime'] or terms['policy_version']!=POLICY:
                        cards.append(policy_card('Read before payment',REFUND_POLICY,
                                                 'Refunds are based on the amount paid per ticket after discounts.'))
                        forms.append(form('Cancellation and refund agreement','accept-policy',ident,[f('agree','I have read, understand and agree to these policies','bool',False)], submit_label='Accept policy'))
                    else:
                        holders=[]
                        for t in s.tickets(ident):
                            h=db.get('TICKET_HOLDERS',t['ticket_id']); holders.extend([f('holder_name_'+str(t['ticket_id']),'Attendee name',value=h['full_name']),f('holder_email_'+str(t['ticket_id']),'Attendee email','email',h['email'])])
                        method = f('payment_method', 'Payment method', 'choice',
                                   options=[*PAYMENT_METHODS.items(), ('netbanking', 'Netbanking')])
                        method['options'][-1]['enabled'] = False
                        payment_fields = [
                            dict(f('upi_id', 'UPI ID', 'upi_id'),
                                 visible_when={'payment_method': 'upi'}, local_only=True, hint='name@upi'),
                            dict(f('cardholder_name', 'Name on card'),
                                 visible_when={'payment_method': 'card'}, local_only=True),
                            dict(f('card_number', 'Card number', 'card_number'),
                                 visible_when={'payment_method': 'card'}, local_only=True),
                            dict(f('card_expiry', 'Expiry date', 'card_expiry'),
                                 visible_when={'payment_method': 'card'}, local_only=True, hint='MM/YY'),
                            dict(f('card_cvv', 'CVV', 'card_cvv'),
                                 visible_when={'payment_method': 'card'}, local_only=True),
                        ]
                        forms.append(form('Attendee and payment details', 'confirm-booking', ident,
                                          holders + [method] + payment_fields, submit_label='Confirm booking'))
                        for d in db.all('DISCOUNT_CODES'):
                            if d['discount_code_id']!=b['discount_code_id'] and s.discount_eligible(d,b): cards.append(card('Discount code: '+d['code'],fmt(d['discount_value'])+(' percent off' if d['discount_type']=='PERCENT' else ' INR off'),[['Minimum booking','INR '+str(d['minimum_booking_amount'])],['Expires',fmt(d['valid_until'])]], [act('Apply discount code','apply-discount',ident,{'code':d['code']})]))
                        if b['discount_code_id']:
                            applied=db.get('DISCOUNT_CODES',b['discount_code_id'])
                            cards.append(card('Applied discount: '+applied['code'],'INR '+str(b['discount_amount'])+' off. This amount is reserved until your booking expires.'))
                            actions.append(act('Remove discount','apply-discount',ident,{'code':''}))
                for p in payments:
                    cards.append(card('Payment',p['payment_status'],labeled_fields(p,'payment_reference','payment_id')
                                      + [['Amount','INR '+str(p['amount'])],['Payment method',fmt(p['payment_method'])],['Message',p['failure_reason'] or 'Booking confirmation recorded.']]))
                tickets=s.tickets(ident)
                for t in tickets:
                    actions_t=[nav('View ticket','pass',t['ticket_id'])] if owner and t['ticket_status'] in ('VALID','USED') else []
                    rows = labeled_fields(t,'ticket_id','ticket_code') if owner else labeled_fields(t,'ticket_id')
                    cards.append(card('Ticket',t['ticket_status'],rows,actions=actions_t))
                paid = next((p for p in payments if p['payment_status'] == 'SUCCESS'), None)
                if paid:
                    if owner:
                        actions.append(nav('Receipt','receipt',ident))
                        if any(t['ticket_status'] in ('VALID','USED') for t in tickets) and e['event_status']!='CANCELLED':
                            actions.append(dict(label='Add to calendar',export='calendar',id=ident))
                    valid=[t for t in tickets if t['ticket_status']=='VALID']
                    if valid and owner:
                        if s.rescheduled_after_payment(b, paid):
                            cards.append(card('Full refund after postponement',
                                              'You paid before the schedule changed. If you cancel a valid ticket now, Eventify automatically refunds the full amount paid for it.'))
                        forms.append(form('Cancel tickets','cancel-tickets',ident,[f('ticket_ids','Tickets to cancel','multi',[],options=[(t['ticket_id'],'Ticket code: '+t['ticket_code']) for t in valid]),f('reason','Cancellation reason','multiline')], submit_label='Cancel selected tickets'))
                    if owner and e['end_datetime']<=now() and any(t['ticket_status']=='USED' for t in tickets): actions.append(nav('Write a review','review',e['event_id']))
                for r in db.rows('SELECT r.* FROM REFUNDS r JOIN PAYMENTS p ON p.payment_id=r.payment_id WHERE p.booking_id=:b ORDER BY r.initiated_at',b=ident):
                    cards.append(card('Refund',r['refund_status'],labeled_fields(r,'refund_reference','refund_id')
                                      + [['Amount','INR '+str(r['refund_amount'])],['Reason',r['refund_reason']],['Processing note',r['failure_reason'] or 'Refund status is up to date.']]))
            elif name in ('pass','receipt'):
                if name=='pass':
                    t=db.get('TICKETS',ident); require(t,'Ticket unavailable.',403); b=s.booking(t['booking_id'])
                    require(t['ticket_status'] in ('VALID','USED'),'Ticket unavailable.'); h=db.get('TICKET_HOLDERS',ident); e=db.get('EVENTS',b['event_id'])
                    cards.append(card(e['event_title'],fmt(e['start_datetime']),
                                      labeled_fields(t,'ticket_id','ticket_code')+labeled_fields(b,'booking_reference','event_id')
                                      + [['Attendee',h['full_name']],['Status',t['ticket_status']]],qr=t['qr_token']))
                else:
                    b=s.booking(ident); require(any(p['payment_status']=='SUCCESS' for p in s.payments(ident)),'Receipt is available after confirmation.')
                    e=db.get('EVENTS',b['event_id']); cards.append(card('Eventify receipt',e['event_title'],pairs(b,('attendee_id','discount_code_id','expires_at'))))
                    result['print']=True
            elif name=='saved':
                for w in db.rows('SELECT * FROM WISHLISTS WHERE attendee_id=:u ORDER BY added_at DESC',u=uid):
                    e=db.get('EVENTS',w['event_id']); cards.append(card(e['event_title'],fmt(e['start_datetime']),labeled_fields(e,'event_id'),actions=[nav('View','event',e['event_id']),act('Remove','wishlist',e['event_id'])],image=self.event_image(e)))
            elif name=='waitlists':
                for w in db.rows('SELECT * FROM WAITLISTS WHERE attendee_id=:u ORDER BY joined_at DESC',u=uid):
                    t=db.get('TICKET_TYPES',w['ticket_type_id']); e=db.get('EVENTS',t['event_id']); buttons=[]
                    if w['waitlist_status']=='OFFERED' and not db.get('WAITLIST_CLAIMS',w['waitlist_id']): buttons.append(act('Claim tickets','claim-waitlist',w['waitlist_id']))
                    if w['waitlist_status'] in ('WAITING','OFFERED') and not db.get('WAITLIST_CLAIMS',w['waitlist_id']): buttons.append(act('Leave waitlist','leave-waitlist',w['waitlist_id']))
                    cards.append(card(e['event_title'],w['waitlist_status'],labeled_fields(w,'waitlist_id','ticket_type_id')+labeled_fields(e,'event_id')+[['Ticket type',t['ticket_type_name']],['Quantity',str(w['quantity_requested'])],['Offer expires',fmt(w['offer_expires_at'])]],buttons))
            elif name=='notifications':
                for n in db.rows('SELECT * FROM NOTIFICATIONS WHERE user_id=:u ORDER BY created_at DESC',u=uid): cards.append(card(n['title'],n['message'],[['Received',fmt(n['created_at'])],['Status','Read' if n['read_at'] else 'Unread']],[] if n['read_at'] else [act('Mark as read','read-notification',n['notification_id'])]))
            elif name=='profile':
                cards.append(dict(title='Registered email', subtitle=s.user['email']))
                a=db.get('ATTENDEES',uid)
                forms.append(form('Personal information','profile',None,[f('full_name','Full name',value=s.user['full_name']),f('phone_number','Phone','text',s.user['phone_number'],False),f('date_of_birth','Date of birth · at least 18','birthdate',a['date_of_birth'].strftime('%Y-%m-%d') if a['date_of_birth'] else None,False),f('reminders','Event reminders','bool',(a['preferences'] or {}).get('reminders',True))], submit_label='Save changes'))
                forms.append(form('Change password','password',None,[f('current','Current password','password'),f('password','New password','password')], submit_label='Update password'))
                for invitation in db.rows("SELECT * FROM CO_ORGANIZERS WHERE organizer_id=:u AND invitation_status='PENDING'",u=uid): cards.append(card('Team invitation',db.get('EVENTS',invitation['event_id'])['event_title'],actions=[act('Accept','respond-invite',invitation['co_organizer_id'],{'status':'ACCEPTED'}),act('Decline','respond-invite',invitation['co_organizer_id'],{'status':'DECLINED'})]))
            elif name=='review':
                e=db.get('EVENTS',ident); require(e and e['end_datetime']<=now(),'Review after the event ends.')
                require(db.one("SELECT t.ticket_id FROM TICKETS t JOIN BOOKINGS b ON b.booking_id=t.booking_id WHERE b.event_id=:e AND b.attendee_id=:u AND t.ticket_status='USED' FETCH FIRST 1 ROW ONLY",e=ident,u=uid),'Only checked-in attendees may review.')
                old=db.one('SELECT * FROM REVIEWS WHERE event_id=:e AND attendee_id=:u',e=ident,u=uid) or {}
                forms.append(form('Review '+e['event_title'],'review',ident,[f('rating','Rating','choice',str(old.get('rating',5)),options=choices(range(1,6))),f('review_title','Title',value=old.get('review_title'),required=False),f('review_text','Review','multiline',old.get('review_text'),False)], submit_label='Submit review'))
            elif name=='organizer':
                require(db.get('ORGANIZERS',uid),'Organizer account required.',403)
                actions.extend([nav('Create event','event-editor'),nav('Venues','venues')])
                organization=db.get('ORGANIZERS',uid)
                cards.append(card('Organizer verification',organization['verification_status']+' - Admin verification is required before submitting events.'))
                cards.append(policy_card('Hosting and booking policy',HOSTING_POLICY,HOSTING_NOTE))
                for e in db.rows(
                    """SELECT e.* FROM EVENTS e
                       WHERE (e.organizer_id=:u OR EXISTS (
                           SELECT 1 FROM CO_ORGANIZERS c WHERE c.event_id=e.event_id
                           AND c.organizer_id=:u AND c.invitation_status='ACCEPTED'
                       )) AND NOT EXISTS (
                           SELECT 1 FROM AUDIT_LOGS a WHERE a.entity_type='EVENTS'
                           AND a.entity_id=e.event_id AND a.actor_user_id=:u
                           AND a.action_type='EVENT_REMOVED_FROM_WORKSPACE'
                       )
                       ORDER BY e.start_datetime""", u=uid,
                ):
                    buttons = [nav('Manage','manage',e['event_id']),nav('Browse','event',e['event_id'])]
                    if e['organizer_id'] == uid:
                        buttons.append(act('Delete from workspace', 'remove-workspace-event', e['event_id']))
                    cards.append(card(e['event_title'],e['event_status'],actions=buttons,image=self.event_image(e)))
            elif name=='manage':
                e, grants = s.event_workspace(ident)
                result['title'] = e['event_title']
                cards.append(card('Event status',e['event_status'],labeled_fields(e,'event_id')+[['Review feedback',e['rejection_reason'] or 'No rejection feedback']]))
                if 'edit' in grants and e['event_status'] != 'CANCELLED': actions.append(nav('Edit event','event-editor',ident))
                if 'tickets' in grants: actions.append(nav('Tickets and discounts','inventory',ident))
                if 'team' in grants: actions.append(nav('Team','team',ident))
                if 'checkin' in grants and e['event_status'] != 'CANCELLED': actions.append(nav('Check-in','checkin',ident))
                if 'edit' not in grants: return result
                if e['event_status'] in ('DRAFT','REJECTED'): actions.append(act('Submit for approval','submit-event',ident))
                if e['event_status']=='PUBLISHED' or (e['event_status']=='POSTPONED' and e['reviewed_at']):
                    forms.append(form('Postpone event','event-status',ident,[
                        f('start_datetime','New start date and time (IST)','datetime'),
                        f('end_datetime','New end date and time (IST)','datetime'),
                        f('reason','Reason','multiline'),
                    ],{'decision':'Postpone'},submit_label='Postpone event'))
                if e['event_status'] not in ('CANCELLED','COMPLETED'):
                    forms.append(form('Cancel event','event-status',ident,[
                        f('reason','Reason','multiline'),
                    ],{'decision':'Cancel'},submit_label='Cancel event'))
                bookings=db.rows('SELECT * FROM BOOKINGS WHERE event_id=:e ORDER BY booking_datetime DESC',e=ident)
                paid=db.one("SELECT COALESCE(SUM(p.amount),0) revenue FROM PAYMENTS p JOIN BOOKINGS b ON b.booking_id=p.booking_id WHERE b.event_id=:e AND p.payment_status='SUCCESS'",e=ident)['revenue']
                cards.append(card('Overview','Booking summary',[['Bookings',str(len(bookings))],['Gross receipts','INR '+str(paid)]]))
                for b in bookings:
                    cards.append(card('Booking',b['booking_status'],labeled_fields(b,'booking_reference','booking_id')
                                      + [['Attendee',db.get('USERS',b['attendee_id'])['full_name']],['Ticket count',str(len(s.tickets(b['booking_id'])))]]))
            elif name in ('event-editor','tier-editor','discount-editor','venue-editor','category-editor'):
                return self.editor(name,ident,args)
            elif name=='inventory':
                e = s.event_access(ident, 'tickets')
                editable = e['event_status'] != 'CANCELLED'
                if editable:
                    actions.extend([nav('Add ticket type','tier-editor',None,event_id=ident),nav('Create offer','discount-editor',None,event_id=ident)])
                for t in s.types(ident):
                    cards.append(card(t['ticket_type_name'],'INR '+str(t['price']),labeled_fields(t,'ticket_type_id')+[['Available',str(s.available(t['ticket_type_id']))]], [nav('Edit','tier-editor',t['ticket_type_id'],event_id=ident)] if editable else []))
                for d in db.rows('SELECT * FROM DISCOUNT_CODES WHERE event_id=:e OR (event_id IS NULL AND created_by_organizer_id=:u)',e=ident,u=uid):
                    buttons = [nav('Edit','discount-editor',d['discount_code_id'],event_id=ident)] if editable else []
                    if editable and d['is_active']:
                        buttons.append(act('Remove discount','remove-discount',d['discount_code_id']))
                    cards.append(card('Discount offer','Active' if d['is_active'] else 'Inactive',
                                      [['Discount code',d['code']]]+labeled_fields(d,'discount_code_id')+[['Minimum booking','INR '+str(d['minimum_booking_amount'])],['Uses',str(d['usage_count'])]], buttons))
            elif name=='venues':
                require(db.get('ORGANIZERS',uid) or db.get('ADMINS',uid),'Organizer access required.',403); actions.append(nav('Add venue','venue-editor'))
                for v in db.all('VENUES'): cards.append(card(v['venue_name'],v['address']+', '+v['city'],labeled_fields(v,'venue_id')+[['Capacity',str(v['capacity'])]], [nav('Edit','venue-editor',v['venue_id'])] if db.get('ADMINS',uid) else []))
            elif name=='team':
                e=s.event_access(ident,'team'); is_owner=e['organizer_id']==uid
                if is_owner: forms.append(form('Invite registered organizer','invite',ident,[f('email','Email','email'),f('assigned_role','Role',value='Event manager')]+[f(k,k.title(),'bool',False) for k in ('edit','tickets','checkin','team')], submit_label='Send invitation'))
                for c in db.rows('SELECT * FROM CO_ORGANIZERS WHERE event_id=:e',e=ident): cards.append(card(db.get('USERS',c['organizer_id'])['full_name'],c['assigned_role']+' · '+c['invitation_status'],pairs(c['permissions'] or {}),[act('Revoke access','revoke-invite',c['co_organizer_id'])] if is_owner and c['invitation_status']!='REVOKED' else []))
            elif name=='checkin':
                e = s.event_access(ident, 'checkin')
                if e['event_status'] != 'CANCELLED':
                    forms.append(form('Check in a ticket','checkin',ident,[f('token','Scan ticket QR code','scan'),f('location','Entry point',required=False)], submit_label='Check in'))
                for t in db.rows(
                    """SELECT t.ticket_id, t.ticket_code, t.booking_id, t.ticket_status, h.full_name
                       FROM CHECKINS c
                       JOIN TICKETS t ON t.ticket_id=c.ticket_id
                       JOIN BOOKINGS b ON b.booking_id=t.booking_id
                       JOIN TICKET_HOLDERS h ON h.ticket_id=t.ticket_id
                       WHERE b.event_id=:e AND c.checkin_status='SUCCESS'
                       ORDER BY h.full_name, t.ticket_id""",
                    e=ident,
                ):
                    cards.append(card(t['full_name'],t['ticket_status'],labeled_fields(t,'ticket_id','ticket_code','booking_id')))
            elif name.startswith('admin') or name=='audit':
                return self.admin_screen(name,ident,args)
            else: raise Problem('Screen unavailable.',404)
        return result
    def editor(self,name,ident,args):
        s=self.s; db=self.db; uid=s.uid
        result=dict(title=name.replace('-',' ').title(),cards=[],forms=[],actions=[])
        fields=[]; payload={}
        if name=='event-editor':
            require(db.get('ORGANIZERS',uid),'Organizer account required.',403)
            old=s.event_access(ident) if ident else {}
            require(old.get('event_status') != 'CANCELLED', 'Cancelled events cannot be edited.')
            categories=[(c['category_id'],c['category_name']) for c in db.all('CATEGORIES') if c['is_active']]
            venues=[(v['venue_id'],v['venue_name']+' · '+v['city']) for v in db.all('VENUES')]
            fields=[f('event_title','Event title',value=old.get('event_title')),f('description','Description','multiline',old.get('description')),
                f('category_id','Category','choice',str(old['category_id']) if old else None,options=categories),f('venue_id','Venue','choice',str(old['venue_id']) if old else None,options=venues),
                f('start_datetime','Event starts · IST','datetime',old.get('start_datetime')),f('end_datetime','Event ends · IST','datetime',old.get('end_datetime')),
                f('booking_start_datetime','Booking opens · IST (default calculated)','datetime',old.get('booking_start_datetime'),False),
                f('booking_end_datetime','Booking closes · 24 hours before start','readonly',old.get('booking_end_datetime'),False),f('event_image_url','Image URL',value=old.get('event_image_url'),required=False)]
            command='save-event'; result['cards'].append(policy_card('Hosting policy',HOSTING_POLICY,HOSTING_NOTE)); result['schedule']=True
            if not venues: result['actions'].append(nav('Create a venue first','venue-editor'))
            if not categories: result['cards'].append(card('No active categories','Ask an administrator to add or activate an event category.'))
        elif name in ('tier-editor','discount-editor'):
            eid=integer(args.get('event_id')); event=s.event_access(eid,'tickets'); payload={'event_id':eid}
            require(event['event_status'] != 'CANCELLED', 'Cancelled events cannot be edited.')
            if name=='tier-editor':
                old=db.get('TICKET_TYPES',ident) if ident else {}; require(not old or old['event_id']==eid,'Wrong event.',403)
                fields=[f('ticket_type_name','Ticket type name',value=old.get('ticket_type_name')),f('description','Description','multiline',old.get('description'),False),f('price','Price (INR)','number',old.get('price',0)),f('total_quantity','Total allocation','number',old.get('total_quantity',1)),f('max_per_booking','Maximum per booking','number',old.get('max_per_booking',1)),f('sales_start_datetime','Sales start · IST','datetime',old.get('sales_start_datetime',event['booking_start_datetime'])),f('sales_end_datetime','Sales end · IST','datetime',old.get('sales_end_datetime',event['booking_end_datetime'])),f('is_active','Active','bool',bool(old.get('is_active',1)))]; command='save-tier'
            else:
                old=db.get('DISCOUNT_CODES',ident) if ident else {}; require(not old or old['event_id']==eid or (old['event_id'] is None and old['created_by_organizer_id']==uid),'Offer unavailable.',403)
                prices=[t['price'] for t in s.types(eid) if t['is_active']]
                fields=[f('code','Discount code',value=old.get('code')),f('discount_type','Discount type','choice',old.get('discount_type','PERCENT'),options=choices(['PERCENT','FIXED'])),f('discount_value','Value · percentage max 100','number',old.get('discount_value',10)),f('minimum_booking_amount','Minimum booking · at least cheapest active ticket','number',old.get('minimum_booking_amount',min(prices) if prices else 0)),f('maximum_discount_amount','Maximum discount (optional)','number',old.get('maximum_discount_amount'),False),f('usage_limit','Total uses (optional)','number',old.get('usage_limit'),False),f('valid_from','Valid from · IST','datetime',old.get('valid_from',now()+timedelta(minutes=1))),f('valid_until','Valid until · IST','datetime',old.get('valid_until',event['booking_end_datetime'])),f('global_offer','Other events hosted by your organization','bool',bool(old and old['event_id'] is None)),f('is_active','Active','bool',bool(old.get('is_active',1)))]; command='save-discount'
                result['cards'].append(policy_card('Discount rules',DISCOUNT_POLICY))
        elif name=='venue-editor':
            require(db.get('ORGANIZERS',uid) or db.get('ADMINS',uid),'Organizer access required.',403)
            if ident: s.admin()
            old=db.get('VENUES',ident) if ident else {}; require(not ident or old,'Venue unavailable.',404); command='save-venue'
            fields=[f(k,label,kind,old.get(k),required) for k,label,kind,required in [('venue_name','Venue name','text',True),('address','Address','multiline',True),('city','City','text',True),('state','State','text',True),('postal_code','Postal code','text',False),('capacity','Capacity','number',True),('contact_number','Contact number','text',False),('accessibility_info','Accessibility information','multiline',False)]]
        else:
            s.admin(); old=db.get('CATEGORIES',ident) if ident else {}; require(not ident or old,'Category unavailable.',404); command='save-category'
            fields=[f('category_name','Category name',value=old.get('category_name')),f('parent_category_id','Parent category','choice',str(old['parent_category_id']) if old.get('parent_category_id') else None,False,[(c['category_id'],c['category_name']) for c in db.all('CATEGORIES') if c['category_id']!=ident]),f('description','Description','multiline',old.get('description'),False),f('is_active','Active','bool',bool(old.get('is_active',1)))]
        entity = {
            'save-event': 'event', 'save-tier': 'ticket type', 'save-discount': 'discount',
            'save-venue': 'venue', 'save-category': 'category',
        }[command]
        title = ('Edit ' if ident else 'New ') + entity
        label = 'Save changes' if ident else 'Create ' + entity
        result['forms'].append(form(title,command,ident,fields,payload,submit_label=label))
        return result

    def admin_screen(self,name,ident,args):
        s=self.s; s.admin(); db=self.db
        result=dict(title=name.replace('-',' ').title(),cards=[],forms=[],actions=[])
        cards,forms,actions=result['cards'],result['forms'],result['actions']
        if name=='admin':
            actions.extend(nav(label,screen) for label,screen in [('Users','admin-users'),('Organizers','admin-organizers'),('Events','admin-events'),('Bookings','admin-bookings'),('Payments','admin-payments'),('Refunds','admin-refunds'),('Discount oversight','admin-discounts'),('Categories','admin-categories'),('Venues','venues'),('Audit trail','audit')])
            cards.append(card('Control center','Platform overview',[[t.title(),str(db.one('SELECT COUNT(*) n FROM '+t)['n'])] for t in ['USERS','EVENTS','BOOKINGS','PAYMENTS']]))
        elif name=='admin-users':
            for user in db.all('USERS'):
                cards.append(card(user['full_name'],user['account_status'],labeled_fields(user,'user_id','email')))
                if user['user_id']!=s.uid: forms.append(form('Manage '+user['full_name'],'user-status',user['user_id'],[f('status','Status','choice',user['account_status'],options=choices(['ACTIVE','SUSPENDED','DEACTIVATED'])),f('reason','Reason','multiline')], submit_label='Update user status'))
        elif name=='admin-organizers':
            for org in db.all('ORGANIZERS'):
                cards.append(card(org['organization_name'] or 'Organizer',org['verification_status'],labeled_fields(org,'organizer_id')))
                forms.append(form('Verify organizer','verify-organizer',org['organizer_id'],[f('status','Decision','choice','VERIFIED',options=choices(['VERIFIED','REJECTED'])),f('reason','Reason (required for rejection)','multiline',required=False)], submit_label='Save decision'))
        elif name=='admin-events':
            for e in db.all('EVENTS'):
                cards.append(card(e['event_title'],e['event_status'],labeled_fields(e,'event_id'),actions=[nav('Inspect event','event',e['event_id'])]))
                if e['event_status']=='PENDING_APPROVAL': forms.append(form('Review '+e['event_title'],'moderate-event',e['event_id'],[f('decision','Decision','choice','Approve',options=choices(['Approve','Reject'])),f('reason','Reason (required for rejection)','multiline',required=False)], submit_label='Save decision'))
        elif name in ('admin-bookings','admin-payments'):
            kind = 'booking' if name == 'admin-bookings' else 'payment'
            records = db.all('BOOKINGS' if kind == 'booking' else 'PAYMENTS')
            for r in reversed(records):
                cards.append(card(kind.capitalize(),r[kind+'_status'],pairs(r),[nav('View booking','booking',r['booking_id'])]))
        elif name=='admin-refunds':
            cards.append(policy_card('Refund review rules',REFUND_REVIEW_POLICY))
            for r in reversed(db.all('REFUNDS')):
                payment=db.get('PAYMENTS',r['payment_id']); booking=db.get('BOOKINGS',payment['booking_id']); basis=db.get('REFUND_BASIS',r['refund_id'])
                cards.append(card('Refund',r['refund_status'],pairs(r)+pairs(basis or {},('refund_id',)),[nav('View booking','booking',booking['booking_id'])]))
                if basis and basis['automatic']:
                    cards.append(policy_card('Automatic policy refund',(
                        ('Action', 'Rule'),
                        ('Manual review', 'Unavailable for automatic refunds.'),
                        ('Retry', 'Keeps the original amount and policy calculation.'),
                    )))
                    if r['refund_status']=='FAILED': actions.append(act('Retry refund (reference: '+r['refund_reference']+')','retry-refund',r['refund_id']))
                elif booking['attendee_id']!=s.uid and r['refund_status'] in ('PENDING','UNDER_REVIEW','FAILED'):
                    forms.append(form('Review refund (reference: '+r['refund_reference']+')','refund-decision',r['refund_id'],[f('decision','Decision','choice','Needs review',options=choices(['Approve','Needs review','Reject','Fail processing'])),f('reason','Decision reason','multiline')], submit_label='Save decision'))
        elif name=='admin-discounts':
            for d in reversed(db.all('DISCOUNT_CODES')):
                control=db.get('DISCOUNT_CONTROLS',d['discount_code_id']); blocked=bool(control and control['restricted'])
                cards.append(card('Discount offer','Admin restricted' if blocked else 'Active' if d['is_active'] else 'Inactive',[['Discount code',d['code']]]+pairs(d,('code',)),[nav('Audit history','audit',d['discount_code_id'])]))
                forms.append(form('Manage discount (code: '+d['code']+')','moderate-discount',d['discount_code_id'],[f('decision','Decision','choice','Remove restriction' if blocked else 'Deactivate',options=choices(['Remove restriction'] if blocked else ['Deactivate'])),f('reason','Mandatory reason','multiline')], submit_label='Save decision'))
        elif name=='admin-categories':
            result['title'] = 'Manage Event Categories'
            actions.append(nav('Create category','category-editor'))
            for c in db.all('CATEGORIES'): cards.append(card(c['category_name'],'Active' if c['is_active'] else 'Inactive',labeled_fields(c,'category_id'),actions=[nav('Edit','category-editor',c['category_id'])]))
        elif name=='audit':
            for entry in db.rows('SELECT * FROM AUDIT_LOGS ORDER BY created_at DESC, audit_log_id DESC'):
                if ident and not (entry['entity_type']=='DISCOUNT_CODES' and entry['entity_id']==ident): continue
                actor=db.get('USERS',entry['actor_user_id']) if entry['actor_user_id'] else None
                old,new=entry['old_values'] or {},entry['new_values'] or {}
                rows=[]
                if entry['entity_type']=='DISCOUNT_CODES':
                    offer=db.get('DISCOUNT_CODES',entry['entity_id'])
                    rows.append(['Discount code',new.get('code') or old.get('code') or (offer['code'] if offer else 'Unavailable')])
                for key in dict.fromkeys(list(old)+list(new)):
                    if old.get(key)==new.get(key) or key in ('password_hash', 'qr_token', 'ticket_code'):
                        continue
                    rows.append([field_label(key),fmt(old.get(key))+' → '+fmt(new.get(key))])
                cards.append(card(entry['action_type'].replace('_',' ').title(),(actor['full_name'] if actor else 'System')+' · '+fmt(entry['created_at']),[['Record type',entry['entity_type']],['Record ID',str(entry['entity_id'])]]+rows))
        else: raise Problem('Screen unavailable.',404)
        return result
