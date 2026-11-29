import re
import secrets
from datetime import timedelta
from decimal import Decimal
from werkzeug.security import generate_password_hash, check_password_hash
from rules import *

EVENT_PERMISSIONS = frozenset({'edit', 'tickets', 'checkin', 'team'})

class Service:
    def __init__(self, db, user=None):
        self.db, self.user = db, user
        self.uid = user['user_id'] if user else None
    def auth(self):
        require(self.user and self.user['account_status']=='ACTIVE', 'Please sign in.', 401)
    def is_admin(self):
        return self.uid is not None and bool(self.db.get('ADMINS', self.uid))
    def attendee_access(self):
        self.auth()
        require(not self.is_admin(), 'Use an attendee account to participate in events.', 403)
    def admin(self):
        self.auth()
        require(self.is_admin(), 'Administrator access required.',403)
    def event_workspace(self, eid):
        self.auth()
        event = self.db.get('EVENTS', eid)
        require(event, 'Event not found.', 404)
        if event['organizer_id'] == self.uid:
            return event, EVENT_PERMISSIONS

        membership = self.db.one(
            """SELECT permissions FROM CO_ORGANIZERS
               WHERE event_id=:e AND organizer_id=:u AND invitation_status='ACCEPTED'""",
            e=eid, u=self.uid,
        )
        permissions = membership['permissions'] if membership else None
        grants = frozenset(
            name for name in EVENT_PERMISSIONS if permissions.get(name) is True
        ) if isinstance(permissions, dict) else frozenset()
        require(grants, 'Event access denied.', 403)
        return event, grants

    def event_access(self, eid, permission='edit', owner=False):
        event, grants = self.event_workspace(eid)
        require(not owner or event['organizer_id'] == self.uid, 'Event access denied.', 403)
        require(permission is None or permission in grants, 'Event access denied.', 403)
        return event

    def booking(self,bid,admin=False):
        if admin:
            self.auth()
        else:
            self.attendee_access()
        booking = self.db.get('BOOKINGS', bid)
        require(booking, 'Booking unavailable.', 403)
        if booking['attendee_id'] != self.uid:
            require(admin and self.is_admin(), 'Booking unavailable.', 403)
        return booking
    def types(self,eid):
        return self.db.rows('SELECT * FROM TICKET_TYPES WHERE event_id=:e',e=eid)

    def bookable_tiers(self, event, tiers, clock):
        if (
            event['event_status'] != 'PUBLISHED'
            or not event['booking_start_datetime'] <= clock < event['booking_end_datetime']
        ):
            return []
        return [
            tier for tier in tiers
            if tier['is_active'] == 1
            and tier['sales_start_datetime'] <= clock < tier['sales_end_datetime']
        ]

    def waitlist_open(self, event, inventory, clock):
        return (
            event['start_datetime'] - clock >= timedelta(hours=24)
            and bool(inventory)
            and all(available == 0 for available in inventory.values())
        )
    def tickets(self,bid):
        return self.db.rows('SELECT * FROM TICKETS WHERE booking_id=:b ORDER BY ticket_id',b=bid)
    def payments(self,bid):
        return self.db.rows('SELECT * FROM PAYMENTS WHERE booking_id=:b',b=bid)
    def available(self,tid,exclude=None):
        tier=self.db.get('TICKET_TYPES',tid)
        used=self.db.one("SELECT COUNT(*) n FROM TICKETS WHERE ticket_type_id=:t AND ticket_status IN ('RESERVED','VALID','USED')",t=tid)['n']
        held=self.db.one("SELECT COALESCE(SUM(w.quantity_requested),0) n FROM WAITLISTS w WHERE w.ticket_type_id=:t AND w.waitlist_status='OFFERED' AND w.offer_expires_at>:n AND NOT EXISTS(SELECT 1 FROM WAITLIST_CLAIMS c WHERE c.waitlist_id=w.waitlist_id) AND (:x IS NULL OR w.waitlist_id<>:x)",t=tid,n=now(),x=exclude)['n']
        return max(0,tier['total_quantity']-used-held)
    def expire(self):
        for b in self.db.rows("SELECT * FROM BOOKINGS WHERE booking_status='PENDING_PAYMENT' AND expires_at<=:n",n=now()):
            if not any(p['payment_status']=='PROCESSING' for p in self.payments(b['booking_id'])):
                self.release(b,'EXPIRED')
        self.db.execute("UPDATE WAITLISTS SET waitlist_status='EXPIRED' WHERE waitlist_status='OFFERED' AND offer_expires_at<=:n AND NOT EXISTS(SELECT 1 FROM WAITLIST_CLAIMS c WHERE c.waitlist_id=WAITLISTS.waitlist_id)",n=now())
    def release(self,b,status):
        self.db.change(self.uid,'BOOKINGS',b['booking_id'],{'booking_status':status},'BOOKING_'+status)
        self.db.execute("UPDATE TICKETS SET ticket_status=:s,cancelled_at=:n WHERE booking_id=:b AND ticket_status='RESERVED'",s='EXPIRED' if status=='EXPIRED' else 'CANCELLED',n=now(),b=b['booking_id'])
        self.db.execute("UPDATE PAYMENTS SET payment_status='CANCELLED' WHERE booking_id=:b AND payment_status IN ('PENDING','FAILED')",b=b['booking_id'])
        claim=self.db.one('SELECT * FROM WAITLIST_CLAIMS WHERE booking_id=:b',b=b['booking_id'])
        if claim:
            self.db.update('WAITLISTS',claim['waitlist_id'],{'waitlist_status':'EXPIRED'})
    def register(self,d):
        email=text(d.get('email'),254).lower()
        require(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email),'Enter a valid email.')
        password=str(d.get('password',''))
        require(8<=len(password)<=128,'Password must have 8–128 characters.')
        role=d.get('role','Attendee')
        require(role in ('Attendee','Organizer'),'Invalid account role.')
        organization_name = None
        if role == 'Organizer':
            supplied_name = d.get('organization_name')
            require(isinstance(supplied_name, str) and supplied_name.strip(),
                    'Enter an organization name to create an organizer account.')
            organization_name = supplied_name.strip()
            require(len(organization_name.encode('utf-8')) <= 200,
                    'Organization name must be at most 200 bytes. Enter a shorter name.')
        user=self.db.insert('USERS',dict(full_name=text(d.get('full_name'),150),email=email,
             phone_number=text(d.get('phone_number'),20,False),password_hash=generate_password_hash(password,method='pbkdf2:sha256:600000'),
             account_status='ACTIVE',created_at=now(),updated_at=now()))
        self.db.insert('ATTENDEES',dict(attendee_id=user['user_id'],date_of_birth=None,preferences={}))
        if role=='Organizer':
            self.db.insert('ORGANIZERS',dict(organizer_id=user['user_id'],organization_name=organization_name,
              organization_description=None,verification_status='PENDING',verified_at=None))
        self.db.audit(user['user_id'],'ACCOUNT_CREATED','USERS',user['user_id'],None,{'full_name':user['full_name'],'role':role})
        return user
    def reserve(self,d):
        self.attendee_access()
        eid=integer(d.get('event_id'))
        event=self.db.get('EVENTS',eid)
        require(event and event['event_status']=='PUBLISHED','Event unavailable.')
        require(event['organizer_id']!=self.uid,'You cannot book your own event.')
        clock=now()
        require(event['booking_start_datetime']<=clock<event['booking_end_datetime'],'Booking is closed.')
        offer=None
        if d.get('waitlist_id'):
            offer=self.db.get('WAITLISTS',integer(d['waitlist_id']))
            require(offer and offer['attendee_id']==self.uid and offer['waitlist_status']=='OFFERED' and offer['offer_expires_at']>clock,'Waitlist offer expired.')
            require(not self.db.get('WAITLIST_CLAIMS',offer['waitlist_id']),'Offer already claimed.')
            items=[{'ticket_type_id':offer['ticket_type_id'],'quantity':offer['quantity_requested']}]
        else:
            items=d.get('items',[])
        require(isinstance(items,list) and items,'Select tickets.')
        selected=[]
        seen=set()
        for item in items:
            tid=integer(item.get('ticket_type_id')); qty=integer(item.get('quantity'),1,99999)
            require(tid not in seen,'Duplicate ticket type.'); seen.add(tid)
            tier=self.db.get('TICKET_TYPES',tid)
            require(tier and tier['event_id']==eid and tier['is_active']==1 and tier['sales_start_datetime']<=clock<tier['sales_end_datetime'],'Ticket type unavailable.')
            require(qty<=tier['max_per_booking'] and qty<=self.available(tid,offer['waitlist_id'] if offer else None),'Requested quantity unavailable.')
            require(len(selected)+qty<=100,'At most 100 tickets per reservation.')
            selected.extend([tier]*qty)
        subtotal=money(sum((Decimal(str(t['price'])) for t in selected),Decimal(0)))
        b=self.db.insert('BOOKINGS',dict(attendee_id=self.uid,event_id=eid,discount_code_id=None,booking_reference='EV-'+secrets.token_hex(10).upper(),
          booking_datetime=clock,booking_status='PENDING_PAYMENT',subtotal_amount=subtotal,discount_amount=0,platform_fee=0,tax_amount=0,currency='INR',
          expires_at=min(clock+timedelta(minutes=15),event['booking_end_datetime'])))
        for tier in selected:
            ticket=self.db.insert('TICKETS',dict(booking_id=b['booking_id'],ticket_type_id=tier['ticket_type_id'],ticket_code='TK-'+secrets.token_hex(12),qr_token=None,
              ticket_price=tier['price'],ticket_status='RESERVED',issued_at=None,cancelled_at=None))
            self.db.insert('TICKET_HOLDERS',dict(ticket_id=ticket['ticket_id'],full_name=self.user['full_name'],email=self.user['email'],paid_share=0))
        if offer:
            self.db.insert('WAITLIST_CLAIMS',dict(waitlist_id=offer['waitlist_id'],booking_id=b['booking_id']))
        self.db.audit(self.uid,'BOOKING_RESERVED','BOOKINGS',b['booking_id'],None,b)
        return b
    def discount_scope(self,discount,event):
        return discount['event_id']==event['event_id'] if discount['event_id'] is not None else discount['created_by_organizer_id']==event['organizer_id']
    def discount_reservations(self,ident,exclude=None):
        return self.db.one("SELECT COUNT(*) n FROM BOOKINGS b WHERE b.discount_code_id=:d AND (:x IS NULL OR b.booking_id<>:x) AND b.booking_status='PENDING_PAYMENT' AND (b.expires_at>:n OR EXISTS(SELECT 1 FROM PAYMENTS p WHERE p.booking_id=b.booking_id AND p.payment_status='PROCESSING'))",d=ident,x=exclude,n=now())['n']
    def discount_eligible(self,discount,b):
        e=self.db.get('EVENTS',b['event_id'])
        reserved=self.discount_reservations(discount['discount_code_id'],b['booking_id'])
        return self.discount_scope(discount,e) and discount['is_active']==1 and discount['valid_from']<=now()<discount['valid_until'] and b['subtotal_amount']>=discount['minimum_booking_amount'] and (discount['usage_limit'] is None or discount['usage_count']+reserved<discount['usage_limit'])
    def apply_discount(self,bid,code):
        b=self.booking(bid)
        self.unpaid(b)
        discount=self.db.one('SELECT * FROM DISCOUNT_CODES WHERE code=:c',c=str(code).strip().upper()) if code else None
        if discount and discount['discount_code_id']==b['discount_code_id']: return b
        if code: require(discount and self.discount_eligible(discount,b),'Offer unavailable for this booking.')
        value=Decimal(0)
        if discount:
            value=Decimal(str(discount['discount_value']))
            if discount['discount_type']=='PERCENT': value=Decimal(str(b['subtotal_amount']))*value/100
            value=min(value,Decimal(str(b['subtotal_amount'])),Decimal(str(discount['maximum_discount_amount'])) if discount['maximum_discount_amount'] is not None else MAX_MONEY)
        return self.db.update('BOOKINGS',bid,dict(discount_code_id=discount['discount_code_id'] if discount else None,discount_amount=value.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)))
    def unpaid(self,b):
        require(b['booking_status']=='PENDING_PAYMENT' and b['expires_at']>now(),'Reservation expired.')
        require(not any(p['payment_status'] in ('PROCESSING','SUCCESS') for p in self.payments(b['booking_id'])),'Payment is already in progress or completed.')
    def cancel_unpaid(self,bid):
        b=self.booking(bid); self.unpaid(b); self.release(b,'CANCELLED')
    def accept_policy(self,bid,d):
        b=self.booking(bid); self.unpaid(b)
        require(d.get('agree') is True,'Read and agree to the cancellation and refund policy.')
        e=self.db.get('EVENTS',b['event_id'])
        data=dict(accepted_at=now(),policy_version=POLICY,event_start=e['start_datetime'])
        if self.db.get('BOOKING_TERMS',bid): self.db.update('BOOKING_TERMS',bid,data)
        else: self.db.insert('BOOKING_TERMS',dict(booking_id=bid,**data))
        self.db.audit(self.uid,'POLICY_ACCEPTED','BOOKINGS',bid,None,data)
    def rescheduled_after_payment(self, booking, payment):
        return bool(self.db.one(
            """SELECT audit_log_id FROM AUDIT_LOGS
               WHERE entity_type='EVENTS' AND entity_id=:event_id
               AND action_type='EVENT_RESCHEDULED' AND created_at>=:paid_at
               FETCH FIRST 1 ROW ONLY""",
            event_id=booking['event_id'], paid_at=payment['completed_at'] or booking['booking_datetime'],
        ))

    def cancel_tickets(self,bid,d):
        b=self.booking(bid)
        ids=d.get('ticket_ids',[])
        require(isinstance(ids,list) and ids,'Select tickets to cancel.')
        ids={integer(x) for x in ids}
        event=self.db.get('EVENTS',b['event_id']); requested=now()
        payment=next((p for p in self.payments(bid) if p['payment_status']=='SUCCESS'),None)
        require(payment,'No confirmed payment.')
        automatic = self.rescheduled_after_payment(b, payment)
        rate = 100 if automatic else refund_rate(event['start_datetime'], requested)
        reason=text(d.get('reason'),1000)
        owned={t['ticket_id']:t for t in self.tickets(bid)}
        require(ids<=owned.keys(),'Ticket does not belong to this booking.',403)
        for tid in sorted(ids):
            ticket=owned[tid]; require(ticket['ticket_status']=='VALID','Ticket is already used or cancelled.')
            self.db.update('TICKETS',tid,{'ticket_status':'CANCELLED','cancelled_at':requested})
            holder=self.db.get('TICKET_HOLDERS',tid)
            amount=refund_amount(holder['paid_share'],rate)
            if amount>0:
                refund=self.db.insert('REFUNDS',dict(payment_id=payment['payment_id'],ticket_id=tid,initiated_by_admin_id=None,
                    refund_reference='RF-'+secrets.token_hex(12),idempotency_key='ticket-'+str(tid),refund_amount=amount,refund_reason=reason,
                    refund_status='PROCESSING' if automatic else 'PENDING',gateway_refund_id=None,attempt_count=0,initiated_at=requested,completed_at=None,failure_reason=None))
                self.db.insert('REFUND_BASIS',dict(refund_id=refund['refund_id'],requested_at=requested,event_start=event['start_datetime'],paid_share=holder['paid_share'],percentage=rate,policy_version=POLICY,automatic=int(automatic)))
            self.db.audit(self.uid,'TICKET_CANCELLED','TICKETS',tid,ticket,{'refund_percentage':rate,'refund_amount':amount,'reason':reason})
        if all(t['ticket_status'] not in ('VALID','USED') for t in self.tickets(bid)):
            status='PARTIALLY_REFUNDED' if any(t['ticket_status']=='REFUNDED' for t in self.tickets(bid)) else 'CANCELLED'
            self.db.update('BOOKINGS',bid,{'booking_status':status})
        self.db.notice(self.uid,event['event_id'],'Cancellation recorded','Your eligible refund requests are available in your booking.')
    def require_available_venue(self, venue_id, start, end, event_id=None):
        conflict = self.db.one(
            """SELECT event_id FROM EVENTS
               WHERE venue_id=:venue_id
                 AND event_status IN ('PUBLISHED','ONGOING')
                 AND start_datetime<:ends AND end_datetime>:starts
                 AND (:event_id IS NULL OR event_id<>:event_id)
               FETCH FIRST 1 ROW ONLY""",
            venue_id=venue_id, starts=start, ends=end, event_id=event_id,
        )
        require(not conflict, 'This venue is already booked for an overlapping event. Choose another venue or time.', 409)

    def save_event(self,ident,d):
        self.auth(); org=self.db.get('ORGANIZERS',self.uid)
        require(org,'Organizer account required.',403)
        before=self.event_access(ident) if ident else None
        require(not before or before['event_status'] not in ('CANCELLED','COMPLETED','ONGOING'),'This event can no longer be edited.')
        category=self.db.get('CATEGORIES',integer(d.get('category_id')))
        venue=self.db.get('VENUES',integer(d.get('venue_id')))
        require(category and category['is_active']==1 and venue,'Choose an active category and venue.')
        start,end=date_value(d.get('start_datetime')),date_value(d.get('end_datetime'))
        opens=date_value(d['booking_start_datetime']) if d.get('booking_start_datetime') else None
        preserved=before and start==before['start_datetime'] and end==before['end_datetime'] and category['category_id']==before['category_id'] and opens==before['booking_start_datetime']
        if preserved:
            opening,closing=opens,before['booking_end_datetime']
            require(start>now(),'Past events cannot be edited.')
        else:
            opening,closing=schedule(category['category_name'],start,end,opens)
        self.require_available_venue(venue['venue_id'], start, end, ident)
        require(not before or not self.db.one("SELECT t.ticket_id FROM TICKETS t JOIN BOOKINGS b ON b.booking_id=t.booking_id WHERE b.event_id=:e AND t.ticket_status IN ('VALID','USED') FETCH FIRST 1 ROW ONLY",e=ident) or preserved or before['event_status']=='POSTPONED','Use postponement for a sold event’s schedule.')
        if before:
            require(sum(t['total_quantity'] for t in self.types(ident))<=venue['capacity'],'Venue capacity is below ticket allocations.')
        values=dict(category_id=category['category_id'],venue_id=venue['venue_id'],event_title=text(d.get('event_title'),200),description=text(d.get('description'),100000),
          event_image_url=text(d.get('event_image_url'),1000,False),start_datetime=start,end_datetime=end,booking_start_datetime=opening,booking_end_datetime=closing,event_status='DRAFT',rejection_reason=None,reviewed_by_admin_id=None,reviewed_at=None,updated_at=now())
        if not before: values.update(organizer_id=self.uid,created_at=now(),reviewed_by_admin_id=None,cancellation_reason=None,rejection_reason=None,reviewed_at=None)
        return self.db.change(self.uid,'EVENTS',ident,values,'EVENT_SAVED')
    def validate_event_ready(self,event):
        category=self.db.get('CATEGORIES',event['category_id'])
        require(category and category['is_active']==1,'Choose an active category before submission.')
        opening,closing=schedule(category['category_name'],event['start_datetime'],event['end_datetime'],event['booking_start_datetime'],existing=True)
        require(event['booking_end_datetime']==closing and closing>now(),'Booking must close 24 hours before the event and remain open in the future.')
        self.require_available_venue(event['venue_id'], event['start_datetime'], event['end_datetime'], event['event_id'])
        tiers=self.types(event['event_id'])
        require(any(t['is_active'] for t in tiers),'Create at least one active ticket type first.')
        venue=self.db.get('VENUES',event['venue_id'])
        require(venue and sum(t['total_quantity'] for t in tiers)<=venue['capacity'],'Ticket allocations exceed venue capacity.')
        for tier in tiers:
            if tier['is_active']:
                require(opening<=tier['sales_start_datetime']<tier['sales_end_datetime']<=closing and tier['sales_end_datetime']>now(),'Update active ticket sales dates to fit the event booking window.')

    def save_tier(self,eid,ident,d):
        event=self.event_access(eid,'tickets'); before=self.db.get('TICKET_TYPES',ident) if ident else None
        require(not ident or before,'Ticket type unavailable.',404)
        require(event['event_status'] not in ('CANCELLED','COMPLETED','ONGOING'),'Ticket sales cannot be edited for this event.')
        require(not before or before['event_id']==eid,'Wrong event.',403)
        qty=integer(d.get('total_quantity')); maximum=integer(d.get('max_per_booking'),1,min(qty,99999))
        allocated=sum(t['total_quantity'] for t in self.types(eid) if t['ticket_type_id']!=ident)
        require(allocated+qty<=self.db.get('VENUES',event['venue_id'])['capacity'],'Ticket allocations exceed venue capacity.')
        if before: require(qty>=before['total_quantity']-self.available(ident),'Quantity below sold, reserved or offered tickets.')
        start=date_value(d.get('sales_start_datetime')); end=date_value(d.get('sales_end_datetime'))
        require(event['booking_start_datetime']<=start<end<=event['booking_end_datetime'],'Sales must fit the event booking window.')
        require((before and start==before['sales_start_datetime']) or start>=now(),'New sales dates cannot be in the past.')
        require(end>now(),'Sales must end in the future.')
        return self.db.change(self.uid,'TICKET_TYPES',ident,dict(event_id=eid,ticket_type_name=text(d.get('ticket_type_name'),100),description=text(d.get('description'),500,False),
          price=money(d.get('price')),total_quantity=qty,max_per_booking=maximum,sales_start_datetime=start,sales_end_datetime=end,is_active=int(bool(d.get('is_active',True)))),'TICKET_TYPE_SAVED')
    def save_discount(self,eid,ident,d):
        event=self.event_access(eid,'tickets'); old=self.db.get('DISCOUNT_CODES',ident) if ident else None
        require(not old or old['event_id']==eid or (old['event_id'] is None and old['created_by_organizer_id']==self.uid),'Offer unavailable.',403)
        require(not ident or old,'Offer unavailable.',404)
        require(event['event_status'] not in ('CANCELLED','COMPLETED','ONGOING') and event['booking_end_datetime']>now(),'Offers cannot be edited after bookings close.')
        require(isinstance(d.get('global_offer',False),bool) and isinstance(d.get('is_active',True),bool),'Offer settings must be true or false.')
        global_offer=d.get('global_offer',False)
        scope=None if global_offer else eid
        if old and old['event_id']!=scope:
            require(old['created_by_organizer_id']==self.uid and event['organizer_id']==self.uid,'Only the offer owner can change its scope.',403)
            require(not self.db.one('SELECT booking_id FROM BOOKINGS WHERE discount_code_id=:d FETCH FIRST 1 ROW ONLY',d=ident),'An offer used by a booking cannot change scope. Create a new offer instead.')
        require(not global_offer or event['organizer_id']==self.uid,'Only owner can create a cross-event code.',403)
        control=self.db.get('DISCOUNT_CONTROLS',ident) if ident else None
        active=bool(d.get('is_active',True)); require(not active or not control or not control['restricted'],'Admin restriction must be removed first.')
        kind=d.get('discount_type'); require(kind in ('FIXED','PERCENT'),'Choose a discount type.')
        value=money(d.get('discount_value'),Decimal('.01')); require(kind!='PERCENT' or value<=100,'Percentage cannot exceed 100.')
        minimum=money(d.get('minimum_booking_amount'))
        if global_offer:
            tiers=self.db.rows("SELECT t.* FROM TICKET_TYPES t JOIN EVENTS e ON e.event_id=t.event_id WHERE e.organizer_id=:u AND e.event_status NOT IN ('CANCELLED','COMPLETED') AND e.end_datetime>:n AND t.is_active=1",u=self.uid,n=now())
        else: tiers=[t for t in self.types(eid) if t['is_active']==1]
        require(tiers and minimum>=min(t['price'] for t in tiers),'Minimum booking amount must be at least the cheapest active ticket in this offer’s scope.')
        start,end=date_value(d.get('valid_from')),date_value(d.get('valid_until'))
        require((old and start==old['valid_from']) or start>=now(),'New or changed start cannot be in the past.')
        require(end>start and end>now(),'Expiry must be after start and in the future.')
        if not global_offer:
            require(event['booking_start_datetime']<=start<end<=event['booking_end_datetime'],'Offer dates must fit the event booking window.')
        limit=integer(d['usage_limit']) if d.get('usage_limit') not in (None,'') else None
        used=old['usage_count'] if old else 0
        reserved=self.discount_reservations(ident) if old else 0
        require(limit is None or limit>=used+reserved,'Usage limit below used or reserved redemptions.')
        data=dict(event_id=None if global_offer else eid,created_by_organizer_id=old['created_by_organizer_id'] if old else self.uid,code=text(text(d.get('code'),50).upper(),50),discount_type=kind,discount_value=value,
          minimum_booking_amount=minimum,maximum_discount_amount=money(d['maximum_discount_amount'],Decimal('.01')) if d.get('maximum_discount_amount') not in (None,'') else None,
          usage_limit=limit,usage_count=used,valid_from=start,valid_until=end,is_active=int(active))
        return self.db.change(self.uid,'DISCOUNT_CODES',ident,data,'DISCOUNT_UPDATED' if old else 'DISCOUNT_CREATED')
    def command(self,name,ident,d):
        self.expire()
        if name=='reserve': return {'booking_id':self.reserve(d)['booking_id']}
        if name in ('wishlist', 'waitlist', 'leave-waitlist', 'claim-waitlist', 'review'):
            self.attendee_access()
        else:
            self.auth()
        if name=='profile':
            before=self.db.get('ATTENDEES',self.uid)
            born=birth_date(d.get('date_of_birth'))
            reminders=d.get('reminders',True)
            require(isinstance(reminders,bool),'Choose a valid reminder preference.')
            preferences=dict(before['preferences'] or {})
            preferences['reminders']=reminders
            self.db.change(self.uid,'USERS',self.uid,dict(full_name=text(d.get('full_name'),150),phone_number=text(d.get('phone_number'),20,False),updated_at=now()),'PROFILE_UPDATED')
            self.db.change(self.uid,'ATTENDEES',self.uid,dict(date_of_birth=born,preferences=preferences),'PROFILE_UPDATED')
        elif name=='save-event': return {'event_id':self.save_event(ident,d)['event_id']}
        elif name=='remove-workspace-event':
            self.event_access(ident, owner=True)
            removed = self.db.one(
                """SELECT audit_log_id FROM AUDIT_LOGS WHERE entity_type='EVENTS'
                   AND entity_id=:event_id AND actor_user_id=:user_id
                   AND action_type='EVENT_REMOVED_FROM_WORKSPACE' FETCH FIRST 1 ROW ONLY""",
                event_id=ident, user_id=self.uid,
            )
            if not removed:
                self.db.audit(self.uid, 'EVENT_REMOVED_FROM_WORKSPACE', 'EVENTS', ident)
        elif name=='save-tier': self.save_tier(integer(d.get('event_id')),ident,d)
        elif name=='save-discount': self.save_discount(integer(d.get('event_id')),ident,d)
        elif name=='apply-discount': self.apply_discount(ident,d.get('code',''))
        elif name=='accept-policy': self.accept_policy(ident,d)
        elif name=='cancel-unpaid': self.cancel_unpaid(ident)
        elif name=='cancel-tickets': self.cancel_tickets(ident,d)
        elif name=='holders':
            b=self.booking(ident); self.unpaid(b)
            for ticket in self.tickets(ident):
                holder=d.get(str(ticket['ticket_id']),{})
                email=text(holder.get('email'),254)
                require(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email),'Enter valid attendee emails.')
                self.db.update('TICKET_HOLDERS',ticket['ticket_id'],dict(full_name=text(holder.get('full_name'),150),email=email))
        elif name=='wishlist':
            event=self.db.get('EVENTS',ident)
            require(event,'Event unavailable.',404)
            old=self.db.one('SELECT * FROM WISHLISTS WHERE attendee_id=:u AND event_id=:e',u=self.uid,e=ident)
            if old: self.db.execute('DELETE FROM WISHLISTS WHERE wishlist_id=:i',i=old['wishlist_id'])
            else:
                require(event['event_status'] in ('PUBLISHED','ONGOING','COMPLETED','CANCELLED','POSTPONED'),'Event unavailable.',404)
                self.db.insert('WISHLISTS',dict(attendee_id=self.uid,event_id=ident,added_at=now()))
        elif name=='waitlist':
            tier=self.db.get('TICKET_TYPES',ident); require(tier,'Ticket unavailable.')
            event=self.db.get('EVENTS',tier['event_id'])
            require(event['organizer_id']!=self.uid,'You cannot join your own event’s waitlist.')
            clock = now()
            tiers = self.bookable_tiers(event, self.types(event['event_id']), clock)
            inventory = {item['ticket_type_id']: self.available(item['ticket_type_id']) for item in tiers}
            require(ident in inventory, 'Waitlist is closed.')
            require(self.waitlist_open(event, inventory, clock),
                    'Join the waitlist only when all tickets on sale are unavailable and the event is at least 24 hours away.')
            qty=integer(d.get('quantity'),1,min(99999,tier['max_per_booking']))
            require(not self.db.one("SELECT * FROM WAITLISTS WHERE attendee_id=:u AND ticket_type_id=:t AND waitlist_status IN ('WAITING','OFFERED')",u=self.uid,t=ident),'Already on this waitlist.')
            self.db.insert('WAITLISTS',dict(attendee_id=self.uid,guest_email=None,ticket_type_id=ident,quantity_requested=qty,joined_at=now(),waitlist_status='WAITING',offered_at=None,offer_expires_at=None,fulfilled_at=None))
        elif name=='leave-waitlist':
            wait=self.db.get('WAITLISTS',ident); require(wait and wait['attendee_id']==self.uid,'Waitlist unavailable.',403)
            require(wait['waitlist_status'] in ('WAITING','OFFERED') and not self.db.get('WAITLIST_CLAIMS',ident),'This entry cannot be removed.')
            self.db.update('WAITLISTS',ident,{'waitlist_status':'CANCELLED'})
        elif name=='claim-waitlist':
            wait=self.db.get('WAITLISTS',ident); require(wait,'Waitlist unavailable.')
            tier=self.db.get('TICKET_TYPES',wait['ticket_type_id'])
            return {'booking_id':self.reserve({'event_id':tier['event_id'],'waitlist_id':ident})['booking_id']}
        elif name=='read-notification':
            notice=self.db.get('NOTIFICATIONS',ident); require(notice and notice['user_id']==self.uid,'Notification unavailable.',403)
            if notice['read_at'] is None: self.db.update('NOTIFICATIONS',ident,{'read_at':now()})
        elif name=='review':
            event=self.db.get('EVENTS',ident); require(event and event['end_datetime']<=now(),'Review after the event ends.')
            require(self.db.one("SELECT t.ticket_id FROM TICKETS t JOIN BOOKINGS b ON b.booking_id=t.booking_id WHERE b.event_id=:e AND b.attendee_id=:u AND t.ticket_status='USED' FETCH FIRST 1 ROW ONLY",e=ident,u=self.uid),'Only checked-in attendees may review.')
            old=self.db.one('SELECT * FROM REVIEWS WHERE attendee_id=:u AND event_id=:e',u=self.uid,e=ident)
            data=dict(attendee_id=self.uid,event_id=ident,rating=integer(d.get('rating'),1,5),review_title=text(d.get('review_title'),200,False),review_text=text(d.get('review_text'),2000,False),updated_at=now())
            if not old: data['created_at']=now()
            self.db.change(self.uid,'REVIEWS',old['review_id'] if old else None,data,'REVIEW_SAVED')
        elif name=='submit-event':
            event=self.event_access(ident)
            require(event['event_status'] in ('DRAFT','REJECTED'),'Event is not a draft.')
            require(self.db.get('ORGANIZERS',event['organizer_id'])['verification_status']=='VERIFIED','Organizer verification is required.')
            self.validate_event_ready(event)
            self.db.change(self.uid,'EVENTS',ident,{'event_status':'PENDING_APPROVAL','rejection_reason':None,'updated_at':now()},'EVENT_SUBMITTED')
        elif name=='moderate-event':
            self.admin(); event=self.db.get('EVENTS',ident)
            require(event and event['event_status']=='PENDING_APPROVAL','Event is not awaiting approval.')
            approved=d.get('decision')=='Approve'
            require(d.get('decision') in ('Approve','Reject'),'Choose a decision.')
            require(not approved or self.db.get('ORGANIZERS',event['organizer_id'])['verification_status']=='VERIFIED','Verify the organizer first.')
            if approved:
                require(self.db.get('USERS',event['organizer_id'])['account_status']=='ACTIVE','Organizer account must be active before publication.')
                self.validate_event_ready(event)
            reason=None if approved else text(d.get('reason'),1000)
            self.db.change(self.uid,'EVENTS',ident,dict(event_status='PUBLISHED' if approved else 'REJECTED',reviewed_by_admin_id=self.uid,reviewed_at=now(),rejection_reason=reason,updated_at=now()),'EVENT_REVIEWED')
            self.db.notice(event['organizer_id'],ident,'Event reviewed',reason or 'Your event is published.')
        elif name=='verify-organizer':
            self.admin(); require(self.db.get('ORGANIZERS',ident),'Organizer unavailable.',404)
            status=d.get('status'); require(status in ('VERIFIED','REJECTED'),'Choose verification status.')
            require(status!='VERIFIED' or self.db.get('USERS',ident)['account_status']=='ACTIVE','Only active organizers can be verified.')
            reason=text(d.get('reason'),1000,status=='REJECTED')
            self.db.change(self.uid,'ORGANIZERS',ident,{'verification_status':status,'verified_at':now() if status=='VERIFIED' else None},'ORGANIZER_REVIEWED')
            self.db.audit(self.uid,'ORGANIZER_REVIEW_REASON','ORGANIZERS',ident,None,{'decision':status,'reason':reason})
            self.db.notice(ident,None,'Organizer verification updated',reason or 'Your organizer account is verified.')
        elif name=='user-status':
            self.admin(); require(ident!=self.uid,'You cannot change your own account status.')
            require(self.db.get('USERS',ident),'User unavailable.',404)
            status=d.get('status'); require(status in ('ACTIVE','SUSPENDED','DEACTIVATED'),'Invalid status.')
            reason=text(d.get('reason'),1000)
            self.db.change(self.uid,'USERS',ident,{'account_status':status,'updated_at':now()},'USER_STATUS_CHANGED')
            self.db.execute('DELETE FROM AUTH_SESSIONS WHERE user_id=:u',u=ident)
            self.db.audit(self.uid,'USER_STATUS_REASON','USERS',ident,None,{'reason':reason})
        elif name=='remove-discount':
            discount=self.db.get('DISCOUNT_CODES',ident); require(discount,'Offer unavailable.')
            if discount['event_id'] is None: require(discount['created_by_organizer_id']==self.uid,'Owner access required.',403)
            else:
                event = self.event_access(discount['event_id'],'tickets')
                require(event['event_status'] != 'CANCELLED', 'Cancelled events cannot be edited.')
            self.db.change(self.uid,'DISCOUNT_CODES',ident,{'is_active':0},'DISCOUNT_REMOVED')
        elif name=='moderate-discount':
            self.admin(); discount=self.db.get('DISCOUNT_CODES',ident); require(discount,'Offer unavailable.')
            reason=text(d.get('reason'),1000); decision=d.get('decision')
            require(decision in ('Deactivate','Remove restriction'),'Choose a decision.')
            restricted=int(decision=='Deactivate'); previous=self.db.get('DISCOUNT_CONTROLS',ident)
            self.db.change(self.uid,'DISCOUNT_CODES',ident,{'is_active':0},'DISCOUNT_ADMIN_CHANGED')
            control=dict(admin_id=self.uid,restricted=restricted,reason=reason,updated_at=now())
            if previous: self.db.update('DISCOUNT_CONTROLS',ident,control)
            else: self.db.insert('DISCOUNT_CONTROLS',dict(discount_code_id=ident,**control))
            self.db.audit(self.uid,'DISCOUNT_ADMIN_DECISION','DISCOUNT_CODES',ident,previous,control)
        elif name=='refund-decision':
            self.admin(); refund=self.db.get('REFUNDS',ident); require(refund,'Refund unavailable.')
            payment=self.db.get('PAYMENTS',refund['payment_id']); booking=self.db.get('BOOKINGS',payment['booking_id'])
            require(booking['attendee_id']!=self.uid,'Your refunds are processed automatically; self-review is prohibited.',403)
            basis=self.db.get('REFUND_BASIS',ident)
            require(basis,'Refund calculation is missing. Reconciliation is required.')
            require(not basis['automatic'],'Automatic refunds cannot be manually reviewed.')
            require(refund['refund_status'] in ('PENDING','UNDER_REVIEW','FAILED'),'Refund not reviewable.')
            decision=d.get('decision'); require(decision in ('Approve','Needs review','Reject','Fail processing'),'Choose a decision.')
            reason=text(d.get('reason'),1000)
            status={'Approve':'PROCESSING','Needs review':'UNDER_REVIEW','Reject':'REJECTED','Fail processing':'FAILED'}[decision]
            require(refund['attempt_count']<99999 or decision!='Fail processing','Refund attempt limit reached. Reconciliation is required.')
            self.db.change(self.uid,'REFUNDS',ident,{'refund_status':status,'initiated_by_admin_id':self.uid,'failure_reason':reason if status!='PROCESSING' else None,'attempt_count':refund['attempt_count']+(1 if decision=='Fail processing' else 0)},'REFUND_REVIEWED')
            self.db.audit(self.uid,'REFUND_DECISION_REASON','REFUNDS',ident,None,{'decision':decision,'reason':reason,'refund_amount':refund['refund_amount']})
        elif name=='retry-refund':
            self.admin(); refund=self.db.get('REFUNDS',ident)
            require(refund and refund['refund_status']=='FAILED','Only failed refunds may be retried.')
            basis=self.db.get('REFUND_BASIS',ident)
            require(basis and basis['automatic'],'Use refund review for a manual refund.')
            self.db.change(self.uid,'REFUNDS',ident,{'refund_status':'PROCESSING','failure_reason':None},'AUTOMATIC_REFUND_RETRIED')
        elif name=='checkin':
            event=self.event_access(ident,'checkin'); token=text(d.get('token'),128)
            ticket=self.db.one('SELECT t.* FROM TICKETS t JOIN BOOKINGS b ON b.booking_id=t.booking_id WHERE b.event_id=:e AND t.qr_token=:q',e=ident,q=token)
            require(ticket and ticket['ticket_status']=='VALID','Ticket is invalid, cancelled or already used.')
            require(event['event_status'] in ('PUBLISHED','ONGOING') and event['start_datetime']-timedelta(hours=2)<=now()<=event['end_datetime'],'Check-in is not open.')
            self.db.insert('CHECKINS',dict(ticket_id=ticket['ticket_id'],checked_in_by=self.uid,checkin_datetime=now(),checkin_status='SUCCESS',checkin_location=text(d.get('location'),200,False),notes=None))
            self.db.update('TICKETS',ticket['ticket_id'],{'ticket_status':'USED'})
            self.db.audit(self.uid,'CHECKED_IN','TICKETS',ticket['ticket_id'])
        elif name=='invite':
            event=self.event_access(ident,owner=True)
            user=self.db.one('SELECT * FROM USERS WHERE email=:e',e=text(d.get('email'),254).lower())
            require(user and self.db.get('ORGANIZERS',user['user_id']) and user['user_id']!=self.uid,'Invite another registered organizer.')
            old=self.db.one('SELECT * FROM CO_ORGANIZERS WHERE event_id=:e AND organizer_id=:u',e=ident,u=user['user_id'])
            require(all(isinstance(d.get(key,False),bool) for key in ('edit','tickets','checkin','team')),'Team permissions must be true or false.')
            require(user['account_status']=='ACTIVE','Invite an active organizer.')
            permissions={key:d.get(key,False) for key in ('edit','tickets','checkin','team')}
            self.db.change(self.uid,'CO_ORGANIZERS',old['co_organizer_id'] if old else None,dict(event_id=ident,organizer_id=user['user_id'],assigned_by=self.uid,assigned_role=text(d.get('assigned_role'),50),permissions=permissions,assigned_at=now(),invitation_status='PENDING'),'TEAM_INVITED')
            self.db.notice(user['user_id'],ident,'Team invitation',event['event_title'])
        elif name=='respond-invite':
            invite=self.db.get('CO_ORGANIZERS',ident); require(invite and invite['organizer_id']==self.uid and invite['invitation_status']=='PENDING','Invitation unavailable.',403)
            status=d.get('status'); require(status in ('ACCEPTED','DECLINED'),'Choose a response.')
            self.db.change(self.uid,'CO_ORGANIZERS',ident,{'invitation_status':status},'INVITATION_RESPONDED')
        elif name=='revoke-invite':
            invite=self.db.get('CO_ORGANIZERS',ident); require(invite,'Invitation unavailable.')
            self.event_access(invite['event_id'],owner=True)
            self.db.change(self.uid,'CO_ORGANIZERS',ident,{'invitation_status':'REVOKED'},'TEAM_ACCESS_REVOKED')
        elif name=='save-venue':
            require(self.db.get('ORGANIZERS',self.uid) or self.db.get('ADMINS',self.uid),'Organizer access required.',403)
            before=self.db.get('VENUES',ident) if ident else None
            if ident:
                self.admin()
                require(before,'Venue unavailable.',404)
            data={k:text(d.get(k),size,k in ('venue_name','address','city','state')) for k,size in [('venue_name',200),('address',500),('city',100),('state',100),('postal_code',15),('contact_number',20),('accessibility_info',1000)]}
            data.update(capacity=integer(d.get('capacity')),latitude=before['latitude'] if before else None,longitude=before['longitude'] if before else None)
            if ident:
                for event in self.db.rows('SELECT * FROM EVENTS WHERE venue_id=:v',v=ident): require(sum(t['total_quantity'] for t in self.types(event['event_id']))<=data['capacity'],'Capacity below allocated tickets.')
            self.db.change(self.uid,'VENUES',ident,data,'VENUE_SAVED')
        elif name=='save-category':
            self.admin(); parent=integer(d['parent_category_id']) if d.get('parent_category_id') else None
            require(not ident or self.db.get('CATEGORIES',ident),'Category unavailable.',404)
            require(isinstance(d.get('is_active',True),bool),'Category active setting must be true or false.')
            visited={ident} if ident else set()
            current=parent
            while current:
                require(current not in visited,'Category hierarchy cannot contain cycles.'); visited.add(current)
                category=self.db.get('CATEGORIES',current); require(category,'Parent category unavailable.'); current=category['parent_category_id']
            self.db.change(self.uid,'CATEGORIES',ident,dict(parent_category_id=parent,category_name=text(d.get('category_name'),100),description=text(d.get('description'),500,False),is_active=int(bool(d.get('is_active',True)))),'CATEGORY_SAVED')
        else: raise Problem('Unknown action.',404)
        return {}

    def advance_waitlists(self):
        self.db.execute("UPDATE EVENTS SET event_status='ONGOING' WHERE event_status='PUBLISHED' AND start_datetime<=:n AND end_datetime>:n",n=now())
        self.db.execute("UPDATE EVENTS SET event_status='COMPLETED' WHERE event_status IN ('PUBLISHED','ONGOING') AND end_datetime<=:n",n=now())
        self.expire()
        for entry in self.db.rows("SELECT * FROM WAITLISTS WHERE waitlist_status IN ('WAITING','OFFERED') ORDER BY joined_at,waitlist_id"):
            tier=self.db.get('TICKET_TYPES',entry['ticket_type_id']); event=self.db.get('EVENTS',tier['event_id'])
            if self.db.get('WAITLIST_CLAIMS',entry['waitlist_id']): continue
            if tier['is_active']!=1 or event['event_status'] in ('CANCELLED','COMPLETED','ONGOING','POSTPONED') or now()>=min(tier['sales_end_datetime'],event['booking_end_datetime']):
                self.db.change(None,'WAITLISTS',entry['waitlist_id'],{'waitlist_status':'CANCELLED' if event['event_status']=='CANCELLED' else 'EXPIRED'},'WAITLIST_CLOSED')
                continue
            user=self.db.get('USERS',entry['attendee_id']) if entry['attendee_id'] else None
            if not user or user['account_status']!='ACTIVE': continue
            if entry['waitlist_status']!='WAITING': continue
            if event['event_status']!='PUBLISHED' or not (tier['sales_start_datetime']<=now()<tier['sales_end_datetime'] and event['booking_start_datetime']<=now()<event['booking_end_datetime']): continue
            if self.available(tier['ticket_type_id'])<entry['quantity_requested']: continue
            until=min(now()+timedelta(minutes=30),tier['sales_end_datetime'],event['booking_end_datetime'])
            self.db.update('WAITLISTS',entry['waitlist_id'],dict(waitlist_status='OFFERED',offered_at=now(),offer_expires_at=until))
            self.db.notice(entry['attendee_id'],event['event_id'],'Waitlist offer available','Claim your reserved tickets before '+until.isoformat()+' UTC.')
    def test_payment(self,bid,d):
        b=self.booking(bid)
        payment_method = 'Local confirmation'
        if 'payment_method' in d:
            method = d['payment_method']
            require(isinstance(method, str) and method in PAYMENT_METHODS, 'Choose UPI or Debit/Credit Card.')
            payment_method = PAYMENT_METHODS[method]
        key=text(d.get('request_key'),128)
        existing=self.db.one('SELECT p.* FROM PAYMENTS p JOIN PAYMENT_REQUESTS r ON r.payment_id=p.payment_id WHERE r.request_key=:k',k=key)
        if existing:
            require(existing['booking_id']==bid,'Request key already used.')
            return existing
        self.unpaid(b)
        event=self.db.get('EVENTS',b['event_id'])
        require(event['event_status']=='PUBLISHED' and event['organizer_id']!=self.uid,'Event is unavailable for payment.')
        terms=self.db.get('BOOKING_TERMS',bid)
        require(terms and terms['event_start']==event['start_datetime'] and terms['policy_version']==POLICY,'Accept the current cancellation policy before payment.')
        if 'holders' in d:
            require(isinstance(d['holders'],dict),'Enter attendee details.')
            self.command('holders',bid,d['holders'])
        discount=self.db.get('DISCOUNT_CODES',b['discount_code_id']) if b['discount_code_id'] else None
        require(not discount or self.discount_scope(discount,event),'Discount belongs to another organizer. Remove it before payment.')
        result=d.get('result','Successful'); require(result in ('Successful','Declined','Awaiting confirmation'),'Select a test result.')
        amount=money(Decimal(str(b['subtotal_amount']))-Decimal(str(b['discount_amount']))+Decimal(str(b['platform_fee']))+Decimal(str(b['tax_amount'])))
        p=self.db.insert('PAYMENTS',dict(booking_id=bid,payment_reference='TEST-'+secrets.token_hex(12),payment_gateway='TEST_ONLY',gateway_transaction_id='TEST-PENDING-'+secrets.token_hex(16),amount=amount,currency='INR',payment_method=payment_method,payment_status='PROCESSING',initiated_at=now(),completed_at=None,failure_reason=None))
        self.db.insert('PAYMENT_REQUESTS',dict(payment_id=p['payment_id'],request_key=key,expected_result='FAILED' if result=='Declined' else 'SUCCESS',resolve_at=now()+timedelta(seconds=20 if result=='Awaiting confirmation' else 0)))
        self.db.audit(self.uid,'TEST_PAYMENT_STARTED','PAYMENTS',p['payment_id'],None,p)
        self.settle_payments()
        return self.db.get('PAYMENTS',p['payment_id'])

    def settle_payments(self):
        for job in self.db.rows("SELECT r.* FROM PAYMENT_REQUESTS r JOIN PAYMENTS p ON p.payment_id=r.payment_id WHERE p.payment_status='PROCESSING' AND r.resolve_at<=:n",n=now()):
            p=self.db.get('PAYMENTS',job['payment_id']); b=self.db.get('BOOKINGS',p['booking_id']); e=self.db.get('EVENTS',b['event_id'])
            if b['booking_status']!='PENDING_PAYMENT' or e['event_status'] not in ('PUBLISHED','ONGOING') or job['resolve_at']>=b['expires_at'] or b['attendee_id']==e['organizer_id']:
                self.db.update('PAYMENTS',p['payment_id'],{'payment_status':'CANCELLED','completed_at':now(),'failure_reason':'Reservation no longer payable.'})
                if b['booking_status']=='PENDING_PAYMENT': self.release(b,'EXPIRED')
                continue
            if job['expected_result']=='FAILED':
                self.db.update('PAYMENTS',p['payment_id'],{'payment_status':'FAILED','completed_at':now(),'failure_reason':'Payment declined.'})
                continue
            discount=self.db.get('DISCOUNT_CODES',b['discount_code_id']) if b['discount_code_id'] else None
            if discount and not self.discount_scope(discount,e):
                self.db.update('PAYMENTS',p['payment_id'],{'payment_status':'FAILED','completed_at':now(),'failure_reason':'Discount scope changed.'}); continue
            self.db.update('PAYMENTS',p['payment_id'],{'payment_status':'SUCCESS','completed_at':now(),'gateway_transaction_id':'TEST-'+str(p['payment_id'])})
            self.db.update('BOOKINGS',b['booking_id'],{'booking_status':'CONFIRMED'})
            tickets=self.tickets(b['booking_id']); shares=allocate(p['amount'],[t['ticket_price'] for t in tickets])
            for t,share in zip(tickets,shares):
                self.db.update('TICKETS',t['ticket_id'],dict(ticket_status='VALID',issued_at=now(),qr_token=secrets.token_urlsafe(32)))
                self.db.update('TICKET_HOLDERS',t['ticket_id'],{'paid_share':share})
            if discount: self.db.update('DISCOUNT_CODES',discount['discount_code_id'],{'usage_count':discount['usage_count']+1})
            claim=self.db.one('SELECT * FROM WAITLIST_CLAIMS WHERE booking_id=:b',b=b['booking_id'])
            if claim: self.db.update('WAITLISTS',claim['waitlist_id'],{'waitlist_status':'FULFILLED','fulfilled_at':now()})
            self.db.audit(None,'TEST_PAYMENT_CONFIRMED','PAYMENTS',p['payment_id'],p,self.db.get('PAYMENTS',p['payment_id']))
            self.db.notice(b['attendee_id'],b['event_id'],'Booking confirmed','Your tickets are ready.')

    def settle_refunds(self):
        for refund in self.db.rows("SELECT * FROM REFUNDS WHERE refund_status='PROCESSING' ORDER BY refund_id"):
            payment=self.db.get('PAYMENTS',refund['payment_id'])
            refunded=self.db.one("SELECT COALESCE(SUM(refund_amount),0) n FROM REFUNDS WHERE payment_id=:p AND refund_status='COMPLETED'",p=payment['payment_id'])['n']
            basis=self.db.get('REFUND_BASIS',refund['refund_id'])
            ticket=self.db.get('TICKETS',refund['ticket_id']) if refund['ticket_id'] else None
            holder=self.db.get('TICKET_HOLDERS',refund['ticket_id']) if ticket else None
            expected=refund_amount(basis['paid_share'],basis['percentage']) if basis else None
            valid_basis=bool(basis and ticket and holder and payment['payment_status']=='SUCCESS' and ticket['booking_id']==payment['booking_id'] and ticket['ticket_status']=='CANCELLED' and basis['paid_share']==holder['paid_share'] and basis['policy_version']==POLICY)
            if expected!=refund['refund_amount'] or not valid_basis or refund['attempt_count']>=99999 or Decimal(str(refunded))+Decimal(str(refund['refund_amount']))>Decimal(str(payment['amount'])):
                self.db.change(None,'REFUNDS',refund['refund_id'],{'refund_status':'ESCALATED','failure_reason':'Refund reconciliation required.'},'REFUND_ESCALATED'); continue
            self.db.change(None,'REFUNDS',refund['refund_id'],dict(refund_status='COMPLETED',attempt_count=refund['attempt_count']+1,completed_at=now(),gateway_refund_id='TEST-REFUND-'+str(refund['refund_id']),failure_reason=None),'TEST_REFUND_COMPLETED')
            self.db.update('TICKETS',refund['ticket_id'],{'ticket_status':'REFUNDED'})
            b=self.db.get('BOOKINGS',payment['booking_id']); tickets=self.tickets(b['booking_id'])
            status='REFUNDED' if all(t['ticket_status']=='REFUNDED' for t in tickets) else 'PARTIALLY_REFUNDED'
            self.db.update('BOOKINGS',b['booking_id'],{'booking_status':status})
            self.db.notice(b['attendee_id'],b['event_id'],'Refund completed','Refund recorded: INR '+str(refund['refund_amount'])+'.')

    def change_event_status(self,eid,d):
        event=self.event_access(eid)
        reason=text(d.get('reason'),1000)
        decision=d.get('decision')
        require(decision in ('Cancel','Postpone'),'Choose cancellation or postponement.')
        require(event['event_status'] not in ('CANCELLED','COMPLETED'),'Event cannot be changed.')
        clock = now()
        notice = reason
        if decision == 'Postpone':
            require(event['event_status'] in ('PUBLISHED', 'POSTPONED')
                    and (event['event_status'] == 'PUBLISHED' or event['reviewed_at']),
                    'Only a published event can be postponed.')
            start, end = date_value(d.get('start_datetime')), date_value(d.get('end_datetime'))
            require(start > event['start_datetime'], 'The new start must be later than the original start.')
            category = self.db.get('CATEGORIES', event['category_id'])
            opening, closing = schedule(category['category_name'], start, end,
                                        event['booking_start_datetime'], clock=clock, existing=True)
            for tier in self.types(eid):
                if tier['is_active'] != 1:
                    continue
                # Preserve custom starts. Extend tiers that previously sold until booking close.
                sales_end = closing if tier['sales_end_datetime'] == event['booking_end_datetime'] else tier['sales_end_datetime']
                if sales_end <= clock:
                    sales_end = closing
                if sales_end != tier['sales_end_datetime']:
                    self.db.change(self.uid, 'TICKET_TYPES', tier['ticket_type_id'],
                                   {'sales_end_datetime': sales_end}, 'TICKET_SALES_RESCHEDULED')
            changes = dict(start_datetime=start,end_datetime=end,booking_start_datetime=opening,
                           booking_end_datetime=closing,event_status='PUBLISHED',updated_at=clock)
            self.validate_event_ready({**event, **changes})
            self.db.change(self.uid,'EVENTS',eid,changes,'EVENT_RESCHEDULED')
            self.db.audit(self.uid,'EVENT_POSTPONEMENT_REASON','EVENTS',eid,None,{'reason':reason})
            local_start, local_end = ((value + timedelta(hours=5, minutes=30)).strftime('%d/%m/%Y %H:%M IST') for value in (start, end))
            notice = f'{reason} New schedule: {local_start} to {local_end}.'
        else:
            self.db.change(self.uid,'EVENTS',eid,{'event_status':'CANCELLED','cancellation_reason':reason,'updated_at':clock},'EVENT_CANCELLED')
        for b in self.db.rows('SELECT * FROM BOOKINGS WHERE event_id=:e',e=eid):
            if b['booking_status']=='PENDING_PAYMENT':
                self.db.execute("UPDATE PAYMENTS SET payment_status='CANCELLED' WHERE booking_id=:b AND payment_status='PROCESSING'",b=b['booking_id'])
                self.release(b,'CANCELLED')
            if decision=='Cancel':
                payment=next((p for p in self.payments(b['booking_id']) if p['payment_status']=='SUCCESS'),None)
                if payment:
                    for ticket in self.tickets(b['booking_id']):
                        if ticket['ticket_status']!='VALID': continue
                        holder=self.db.get('TICKET_HOLDERS',ticket['ticket_id'])
                        self.db.update('TICKETS',ticket['ticket_id'],{'ticket_status':'CANCELLED','cancelled_at':now()})
                        if holder['paid_share']<=0: continue
                        refund=self.db.insert('REFUNDS',dict(payment_id=payment['payment_id'],ticket_id=ticket['ticket_id'],initiated_by_admin_id=None,refund_reference='RF-'+secrets.token_hex(12),idempotency_key='ticket-'+str(ticket['ticket_id']),refund_amount=holder['paid_share'],refund_reason='Event cancelled: '+reason,refund_status='PROCESSING',gateway_refund_id=None,attempt_count=0,initiated_at=now(),completed_at=None,failure_reason=None))
                        self.db.insert('REFUND_BASIS',dict(refund_id=refund['refund_id'],requested_at=now(),event_start=event['start_datetime'],paid_share=holder['paid_share'],percentage=100,policy_version=POLICY,automatic=1))
                    self.db.update('BOOKINGS',b['booking_id'],{'booking_status':'CANCELLED'})
            self.db.notice(b['attendee_id'],eid,'Event postponed' if decision=='Postpone' else 'Event cancelled',notice)
