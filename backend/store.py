import json
from datetime import datetime, date
from decimal import Decimal
import oracledb
oracledb.defaults.fetch_decimals = True
from rules import now

TABLES = {
 'USERS':'user_id','ATTENDEES':'attendee_id','ORGANIZERS':'organizer_id','ADMINS':'admin_id',
 'CATEGORIES':'category_id','VENUES':'venue_id','EVENTS':'event_id','TICKET_TYPES':'ticket_type_id',
 'DISCOUNT_CODES':'discount_code_id','BOOKINGS':'booking_id','TICKETS':'ticket_id','PAYMENTS':'payment_id',
 'REFUNDS':'refund_id','CHECKINS':'checkin_id','REVIEWS':'review_id','WISHLISTS':'wishlist_id',
 'WAITLISTS':'waitlist_id','CO_ORGANIZERS':'co_organizer_id','NOTIFICATIONS':'notification_id','AUDIT_LOGS':'audit_log_id',
 'TICKET_HOLDERS':'ticket_id','BOOKING_TERMS':'booking_id','DISCOUNT_CONTROLS':'discount_code_id',
 'REFUND_BASIS':'refund_id','WAITLIST_CLAIMS':'waitlist_id','PAYMENT_REQUESTS':'payment_id'
}
JSON_FIELDS = {'preferences','permissions','old_values','new_values'}

def serial(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat() + ('Z' if isinstance(value, datetime) else '')
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(type(value).__name__)

def dump(value):
    return json.dumps(value, default=serial, ensure_ascii=False)

class Store:
    def __init__(self, connection):
        self.connection = connection
    def rows(self, sql, **params):
        with self.connection.cursor() as cursor:
            cursor.execute(sql, params)
            if not cursor.description:
                return []
            names = [column[0].lower() for column in cursor.description]
            result = []
            for values in cursor:
                row = {}
                for name, value in zip(names, values):
                    if hasattr(value, 'read'):
                        value = value.read()
                    if name in JSON_FIELDS and value and isinstance(value, (str, bytes, bytearray)):
                        value = json.loads(value)
                    if isinstance(value, Decimal) and (name.endswith('_id') or name in ('id','n','is_active','restricted','automatic','quantity_requested','max_per_booking','total_quantity','usage_count','usage_limit','rating','capacity','attempt_count','percentage')):
                        value = int(value) if value == value.to_integral_value() else value
                    row[name] = value
                result.append(row)
            return result
    def one(self, sql, **params):
        rows = self.rows(sql, **params)
        return rows[0] if rows else None
    def get(self, table, ident):
        return self.one(f'SELECT * FROM {table} WHERE {TABLES[table]}=:id', id=ident)
    def all(self, table):
        if table not in TABLES:
            raise ValueError('Unknown table')
        return self.rows(f'SELECT * FROM {table}')
    def execute(self, sql, **params):
        with self.connection.cursor() as cursor:
            cursor.execute(sql, params)
    def insert(self, table, data):
        data = dict(data)
        pk = TABLES[table]
        if pk not in data:
            data[pk] = self.one('SELECT EVENTIFY_IDS.NEXTVAL id FROM dual')['id']
        columns = list(data)
        self.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(':'+k for k in columns)})",
                     **{k:dump(v) if k in JSON_FIELDS and v is not None else v for k,v in data.items()})
        return data
    def update(self, table, ident, data):
        self.execute(f"UPDATE {table} SET {','.join(k+'=:'+k for k in data)} WHERE {TABLES[table]}=:record_id",
                     record_id=ident, **{k:dump(v) if k in JSON_FIELDS and v is not None else v for k,v in data.items()})
        return self.get(table, ident)
    def audit(self, actor, action, table, ident, before=None, after=None):
        before = {k:v for k,v in before.items() if k != 'password_hash'} if before else before
        after = {k:v for k,v in after.items() if k != 'password_hash'} if after else after
        self.insert('AUDIT_LOGS', dict(actor_user_id=actor, action_type=action, entity_type=table, entity_id=ident,
                    old_values=before,new_values=after,ip_address=None,created_at=now()))
    def change(self, actor, table, ident, data, action):
        before = self.get(table, ident) if ident else None
        after = self.update(table, ident, data) if ident else self.insert(table, data)
        self.audit(actor, action, table, after[TABLES[table]], before, after)
        return after
    def notice(self, user, event, title, message):
        self.insert('NOTIFICATIONS', dict(user_id=user,event_id=event,notification_type='UPDATE',title=title,
                    message=message,channel='IN_APP',delivery_status='DELIVERED',created_at=now(),sent_at=now(),read_at=None))
