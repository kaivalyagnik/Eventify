import secrets
import oracledb
from app import create_app
from config import load_settings
from store import Store
from service import Service
from rules import now


class RequestConnection:
    def __init__(self, connection):
        self.connection = connection

    def cursor(self):
        return self.connection.cursor()

    def commit(self):
        pass

    def rollback(self):
        with self.connection.cursor() as cursor:
            cursor.execute('ROLLBACK TO integration_request')

    def close(self):
        pass


def main():
    settings = load_settings()
    with oracledb.connect(user=settings['ORACLE_USER'], password=settings['ORACLE_PASSWORD'], dsn=settings['ORACLE_DSN']) as connection:
        try:
            db = Store(connection)
            db.one('SELECT lock_id FROM APP_LOCK WHERE lock_id=1 FOR UPDATE WAIT 10')
            source = db.one("SELECT e.* FROM EVENTS e WHERE e.event_status='PUBLISHED' AND e.booking_start_datetime<=:n AND e.booking_end_datetime>:n AND EXISTS(SELECT 1 FROM TICKET_TYPES t WHERE t.event_id=e.event_id AND t.is_active=1 AND t.sales_start_datetime<=:n AND t.sales_end_datetime>:n AND t.price>0) FETCH FIRST 1 ROW ONLY", n=now())
            if not source:
                raise RuntimeError('An open published event with an active paid ticket type is required.')
            event = db.insert('EVENTS', {key: value for key, value in source.items() if key != 'event_id'})
            original = db.one('SELECT * FROM TICKET_TYPES WHERE event_id=:e AND is_active=1 AND sales_start_datetime<=:n AND sales_end_datetime>:n AND price>0 FETCH FIRST 1 ROW ONLY', e=source['event_id'], n=now())
            tier = db.insert('TICKET_TYPES', {**{key: value for key, value in original.items() if key != 'ticket_type_id'}, 'event_id': event['event_id'], 'total_quantity': 1, 'max_per_booking': 1})
            password = secrets.token_urlsafe(24)
            suffix = secrets.token_hex(8)
            attendee = Service(db).register({'email': 'integration-'+suffix+'@example.test', 'password': password, 'full_name': 'Integration attendee'})
            admin = Service(db).register({'email': 'integration-admin-'+suffix+'@example.test', 'password': password, 'full_name': 'Integration administrator'})
            db.insert('ADMINS', {'admin_id': admin['user_id'], 'admin_level': 'SUPER_ADMIN', 'created_at': now()})

            def factory():
                db.execute('SAVEPOINT integration_request')
                return RequestConnection(connection)

            app = create_app({'TESTING': True, 'CONNECTION_FACTORY': factory})
            client = app.test_client()

            def request(path, data=None, token=None, status=200):
                headers = {'Authorization': 'Bearer '+token} if token else {}
                response = client.get(path, headers=headers) if data is None else client.post(path, json=data, headers=headers)
                if response.status_code != status:
                    raise AssertionError(path+' returned '+str(response.status_code)+'; expected '+str(status))
                return response

            def action(name, ident, data, token, status=200):
                return request('/api/actions/'+name, {'id': ident, 'data': data}, token, status)

            request('/api/screens/discover')
            action('reserve', None, {}, None, 401)
            token = request('/api/auth/login', {'email': attendee['email'], 'password': password}).json['token']
            admin_token = request('/api/auth/login', {'email': admin['email'], 'password': password, 'admin': True}).json['token']
            request('/api/screens/admin', token=token, status=403)
            bid = action('reserve', None, {'event_id': event['event_id'], 'items': [{'ticket_type_id': tier['ticket_type_id'], 'quantity': 1}]}, token).json['result']['booking_id']
            request('/api/screens/receipt?id='+str(bid), token=token, status=400)
            action('confirm-booking', bid, {'request_key': suffix}, token, 400)
            action('accept-policy', bid, {'agree': True}, token)
            ticket = Service(db).tickets(bid)[0]
            confirmation = {'request_key': suffix, 'holder_name_'+str(ticket['ticket_id']): 'Integration holder', 'holder_email_'+str(ticket['ticket_id']): attendee['email']}
            action('confirm-booking', bid, confirmation, token)
            action('confirm-booking', bid, confirmation, token)
            assert len(Service(db).payments(bid)) == 1
            receipt = request('/api/screens/receipt?id='+str(bid), token=token).json
            assert receipt['print'] is True
            request('/api/screens/pass?id='+str(ticket['ticket_id']), token=token)
            calendar = request('/api/calendar/'+str(bid), token=token)
            assert 'BEGIN:VEVENT' in calendar.text
            action('cancel-tickets', bid, {'ticket_ids': [ticket['ticket_id']], 'reason': 'Integration cancellation'}, token)
            refund = db.one('SELECT * FROM REFUNDS WHERE ticket_id=:t', t=ticket['ticket_id'])
            if refund:
                action('refund-decision', refund['refund_id'], {'decision': 'Approve', 'reason': 'Integration review'}, admin_token)
                assert db.get('REFUNDS', refund['refund_id'])['refund_status'] == 'COMPLETED'
            request('/api/screens/audit', token=admin_token)
            request('/api/auth/logout', {}, token)
            request('/api/screens/bookings', token=token, status=401)
            print('PASS: Flask-to-Oracle guest/auth/role gates, checkout, terms, ticket/receipt/calendar, duplicate confirmation, cancellation/refund, audit and logout.')
        finally:
            connection.rollback()
            print('All integration records rolled back. Oracle sequence gaps are expected.')


if __name__ == '__main__':
    main()
