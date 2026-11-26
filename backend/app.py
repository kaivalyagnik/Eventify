import hashlib
import re
import secrets
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import BoundedSemaphore, Lock, Thread
import click
import oracledb
from flask import Flask, Response, request, send_from_directory, abort
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash
from config import load_settings
from schema_check import SQL_FOLDER, SQL_FILES
from store import Store, dump
from service import Service
from screens import Screens
from rules import Problem, require, now, integer, text, date_value, schedule
from reset_mail import send_reset_code


def create_app(test_config=None):
    app=Flask(__name__)
    app.config.update(load_settings())
    app.config['MAX_CONTENT_LENGTH']=256*1024
    if test_config: app.config.update(test_config)
    pool=None
    pool_lock=Lock()
    reset_mail_slots = BoundedSemaphore(4)

    def connection():
        nonlocal pool
        if app.config.get('CONNECTION_FACTORY'): return app.config['CONNECTION_FACTORY']()
        require(app.config.get('ORACLE_USER') and app.config.get('ORACLE_PASSWORD') and app.config.get('ORACLE_PASSWORD') != 'replace_locally','Set the Oracle credentials on the Flask server.',503)
        if pool is None:
            with pool_lock:
                if pool is None:
                    pool=oracledb.create_pool(user=app.config['ORACLE_USER'],password=app.config['ORACLE_PASSWORD'],dsn=app.config['ORACLE_DSN'],min=1,max=5,increment=1,tcp_connect_timeout=5,getmode=oracledb.POOL_GETMODE_TIMEDWAIT,wait_timeout=5000)
        con=pool.acquire(); con.call_timeout=15000
        return con

    @contextmanager
    def transaction():
        con=connection()
        try:
            store=Store(con)
            require(store.one('SELECT lock_id FROM APP_LOCK WHERE lock_id=1 FOR UPDATE WAIT 10'), 'Database setup is incomplete: application lock missing.', 503)
            yield store
            con.commit()
        except Exception:
            con.rollback(); raise
        finally: con.close()

    def token_hash(token): return hashlib.sha256(token.encode()).hexdigest()
    def identity(db):
        token=request.headers.get('Authorization','')
        if not token: return None
        require(token.startswith('Bearer '),'Invalid authentication.',401)
        row=db.one("SELECT u.* FROM USERS u JOIN AUTH_SESSIONS s ON s.user_id=u.user_id WHERE s.token_hash=:t AND s.expires_at>:n AND u.account_status='ACTIVE'",t=token_hash(token[7:]),n=now())
        require(row,'Session expired. Please sign in.',401)
        return row
    def roles(db,user):
        if not user: return []
        result=['Attendee']
        if db.get('ORGANIZERS',user['user_id']): result.append('Organizer')
        if db.get('ADMINS',user['user_id']): result.append('Admin')
        return result
    def session(db,user):
        token=secrets.token_urlsafe(48)
        db.execute('INSERT INTO AUTH_SESSIONS(token_hash,user_id,expires_at) VALUES(:t,:u,:e)',t=token_hash(token),u=user['user_id'],e=now()+timedelta(hours=8))
        return dict(token=token,user={'user_id':user['user_id'],'full_name':user['full_name'],'roles':roles(db,user)})
    def answer(data,status=200): return Response(dump(data),status=status,mimetype='application/json')
    def body():
        value=request.get_json(silent=True)
        require(isinstance(value,dict),'Send a JSON object.')
        return value
    def advance(db):
        service=Service(db)
        service.settle_payments(); service.settle_refunds(); service.advance_waitlists()

    @app.errorhandler(Problem)
    def invalid(error): return answer({'error':error.message},error.status)
    @app.errorhandler(oracledb.Error)
    def oracle_error(error):
        detail=error.args[0] if error.args else None
        code=getattr(detail,'code',None)
        if code==1: return answer({'error':'A record with these details already exists.'},409)
        if code in (1400,2290,2291,12899,1438): return answer({'error':'The information violates a database constraint. Check the values and related records.'},400)
        if code in (54,30006,60): return answer({'error':'Another request is updating this record. Retry shortly.'},409)
        app.logger.exception('Oracle request failed')
        return answer({'error':'The database is unavailable. Check the server connection and schema setup.'},503)
    @app.errorhandler(Exception)
    def failure(error):
        if isinstance(error,HTTPException): return answer({'error':error.description},error.code)
        app.logger.exception('Request failed')
        return answer({'error':'The request could not be completed. Check the Flask server log.'},500)

    @app.after_request
    def response_headers(response):
        if request.path.startswith('/api/'):
            response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        return response

    @app.get('/api/health')
    def health(): return answer({
        'status':'running','payments':'test-only','revision':'password-reset-v1',
        'password_reset_email':bool(app.config.get('RESET_MAIL_SENDER') or (
            app.config.get('SMTP_HOST') and app.config.get('SMTP_FROM')
        )),
    })

    @app.get('/api/ready')
    def ready():
        con=connection()
        try:
            db=Store(con)
            require(db.one('SELECT lock_id FROM APP_LOCK WHERE lock_id=1'),'Database setup is incomplete.',503)
            db.rows('SELECT user_id FROM USERS WHERE 1=0')
            db.rows('SELECT token_hash FROM AUTH_SESSIONS WHERE 1=0')
            return answer({'status':'ready','database':'connected','payments':'test-only'})
        finally:
            con.close()

    @app.get('/media/events/<path:filename>')
    def event_cover(filename):
        if not filename.endswith('.jpg'): abort(404)
        return send_from_directory(Path(__file__).resolve().parent/'media'/'events',filename,max_age=86400)

    @app.get('/')
    @app.get('/<path:asset>')
    def web_app(asset='index.html'):
        if asset == 'api' or asset.startswith('api/'):
            abort(404)
        folder=Path(__file__).resolve().parents[1]/'flutter'/'build'/'web'
        return send_from_directory(folder,asset,max_age=0)

    @app.post('/api/auth/register')
    def register():
        with transaction() as db:
            user=Service(db).register(body())
            return answer(session(db,user),201)

    @app.post('/api/auth/login')
    def login():
        d=body()
        require(isinstance(d.get('admin',False),bool),'Invalid login section.')
        require(isinstance(d.get('password'),str) and 8<=len(d['password'])<=128,'Email or password is incorrect, or the account is inactive.',401)
        with transaction() as db:
            user=db.one('SELECT * FROM USERS WHERE email=:e',e=str(d.get('email','')).strip().lower())
            valid=user and check_password_hash(user['password_hash'],str(d.get('password',''))) and user['account_status']=='ACTIVE'
            require(valid,'Email or password is incorrect, or the account is inactive.',401)
            is_admin=bool(db.get('ADMINS',user['user_id']))
            require(is_admin==bool(d.get('admin')),'Use the correct attendee/organizer or admin login section.',403)
            db.audit(user['user_id'],'LOGIN','USERS',user['user_id'])
            return answer(session(db,user))

    @app.post('/api/auth/logout')
    def logout():
        with transaction() as db:
            Service(db, identity(db)).auth()
            db.execute('DELETE FROM AUTH_SESSIONS WHERE token_hash=:t',t=token_hash(request.headers.get('Authorization','')[7:]))
        return answer({'ok':True})

    @app.post('/api/auth/forgot-password')
    def forgot_password():
        mail_sender = app.config.get('RESET_MAIL_SENDER')
        require(mail_sender or (app.config.get('SMTP_HOST') and app.config.get('SMTP_FROM')),
                'Password reset email is unavailable. Contact the Eventify administrator.',503)
        email = body().get('email')
        require(isinstance(email,str) and len(email)<=254 and re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email.strip()),
                'Enter a valid email.')
        require(reset_mail_slots.acquire(blocking=False), 'Please try again shortly.',503)
        sending = False
        try:
            email = email.strip().lower()
            clock = now()
            code = secrets.token_urlsafe(32)
            with transaction() as db:
                user = db.one("SELECT user_id FROM USERS WHERE email=:e AND account_status='ACTIVE'",e=email)
                if user:
                    uid = user['user_id']
                    existing = db.one('SELECT requested_at FROM PASSWORD_RESETS WHERE user_id=:u',u=uid)
                    if existing and existing['requested_at'] > clock-timedelta(minutes=2):
                        user = None
                    else:
                        db.execute('DELETE FROM PASSWORD_RESETS WHERE user_id=:u',u=uid)
                        db.execute('INSERT INTO PASSWORD_RESETS (user_id,token_hash,requested_at,expires_at) VALUES (:u,:t,:n,:e)',
                                   u=uid,t=token_hash(code),n=clock,e=clock+timedelta(minutes=15))
            if user:
                def deliver():
                    try:
                        (mail_sender or send_reset_code)(app.config,email,code)
                    except Exception:
                        app.logger.error('Password reset email delivery failed.')
                    finally:
                        reset_mail_slots.release()
                Thread(target=deliver,daemon=True).start()
                sending = True
        finally:
            if not sending:
                reset_mail_slots.release()
        return answer({'message':'If an active account exists for that email, a reset code will be sent.'},202)

    @app.post('/api/auth/reset-password')
    def reset_password():
        data = body()
        code, password = data.get('code'), data.get('password')
        require(isinstance(code,str) and re.fullmatch(r'[A-Za-z0-9_-]{43}',code.strip()),
                'Reset code is invalid or expired.')
        require(isinstance(password,str) and 8<=len(password)<=128,'Password must have 8-128 characters.')
        require(password==data.get('confirm_password'),'Passwords do not match.')
        with transaction() as db:
            reset = db.one("SELECT r.user_id FROM PASSWORD_RESETS r JOIN USERS u ON u.user_id=r.user_id WHERE r.token_hash=:t AND r.expires_at>:n AND u.account_status='ACTIVE'",
                           t=token_hash(code.strip()),n=now())
            require(reset,'Reset code is invalid or expired.')
            change_password(db,reset['user_id'],password)
        return answer({'ok':True})

    def change_password(db, uid, password):
        db.update('USERS',uid,{'password_hash':generate_password_hash(password,method='pbkdf2:sha256:600000'),'updated_at':now()})
        db.execute('DELETE FROM AUTH_SESSIONS WHERE user_id=:u',u=uid)
        db.execute('DELETE FROM PASSWORD_RESETS WHERE user_id=:u',u=uid)
        db.audit(uid,'PASSWORD_CHANGED','USERS',uid)

    @app.get('/api/screens/<name>')
    def screen(name):
        ident=integer(request.args['id']) if request.args.get('id') else None
        with transaction() as db:
            user=identity(db); advance(db)
            document=Screens(Service(db,user)).screen(name,ident,request.args.to_dict())
            document['roles']=roles(db,user)
            return answer(document)

    @app.post('/api/schedule')
    def preview_schedule():
        d=body()
        with transaction() as db:
            Service(db,identity(db)).auth()
            category=db.get('CATEGORIES',integer(d.get('category_id'))); require(category,'Choose a category.')
            opening,closing=schedule(category['category_name'],date_value(d.get('start_datetime')),date_value(d.get('end_datetime')))
            return answer({'booking_start_datetime':opening,'booking_end_datetime':closing})

    @app.post('/api/actions/<name>')
    def action(name):
        d=body(); ident=integer(d['id']) if d.get('id') else None
        data=d.get('data',{}); require(isinstance(data,dict),'Invalid action data.')
        with transaction() as db:
            user=identity(db); advance(db); service=Service(db,user)
            if name=='reserve' and 'items' not in data:
                data['items']=[{'ticket_type_id':k.removeprefix('quantity_'),'quantity':v} for k,v in data.items() if k.startswith('quantity_') and str(v).strip() not in ('','0')]
            if name=='holders':
                data={k.removeprefix('holder_name_'):{'full_name':v,'email':data.get('holder_email_'+k.removeprefix('holder_name_'))} for k,v in data.items() if k.startswith('holder_name_')}
            if name=='confirm-booking':
                confirmation={'request_key':data.get('request_key'),'result':'Successful'}
                if any(k.startswith('holder_') for k in data):
                    confirmation['holders']={k.removeprefix('holder_name_'):{'full_name':v,'email':data.get('holder_email_'+k.removeprefix('holder_name_'))} for k,v in data.items() if k.startswith('holder_name_')}
                result=service.test_payment(ident,confirmation)
            elif name=='test-payment': result=service.test_payment(ident,data)
            elif name=='event-status': result=service.change_event_status(ident,data)
            elif name=='password':
                service.auth(); require(check_password_hash(user['password_hash'],str(data.get('current',''))),'Current password is incorrect.')
                password=str(data.get('password','')); require(8<=len(password)<=128,'Password must have 8–128 characters.')
                change_password(db,user['user_id'],password)
                result={'signed_out':True}
            else: result=service.command(name,ident,data)
            advance(db)
            return answer({'ok':True,'result':result or {}})

    @app.get('/api/calendar/<int:bid>')
    def calendar_file(bid):
        with transaction() as db:
            service=Service(db,identity(db)); b=service.booking(bid)
            require(any(p['payment_status']=='SUCCESS' for p in service.payments(bid)) and any(t['ticket_status'] in ('VALID','USED') for t in service.tickets(bid)),'Calendar export requires a confirmed active ticket.')
            event=db.get('EVENTS',b['event_id']); require(event['event_status']!='CANCELLED','Event is cancelled.')
            venue=db.get('VENUES',event['venue_id'])
            def escape(v): return str(v).replace('\\','\\\\').replace('\r','').replace('\n','\\n').replace(';','\\;').replace(',','\\,')
            lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Eventify//Events//EN','BEGIN:VEVENT','UID:'+b['booking_reference']+'@eventify',
                   'DTSTAMP:'+now().strftime('%Y%m%dT%H%M%SZ'),'DTSTART:'+event['start_datetime'].strftime('%Y%m%dT%H%M%SZ'),
                   'DTEND:'+event['end_datetime'].strftime('%Y%m%dT%H%M%SZ'),'SUMMARY:'+escape(event['event_title']),
                   'LOCATION:'+escape(venue['venue_name']+', '+venue['address']),'END:VEVENT','END:VCALENDAR']
            return Response('\r\n'.join(lines)+'\r\n',mimetype='text/calendar',headers={'Content-Disposition':'attachment; filename=eventify.ics'})

    @app.cli.command('init-db')
    def init_db():
        con=connection()
        try:
            with con.cursor() as cursor:
                cursor.execute('SELECT COUNT(*) FROM user_objects')
                if cursor.fetchone()[0]:
                    raise click.ClickException('Initialization requires an empty dedicated schema. Existing objects were found; no setup statements were executed.')
            for filename in SQL_FILES:
                for sql in (SQL_FOLDER/filename).read_text(encoding='utf-8-sig').split(';'):
                    if sql.strip():
                        with con.cursor() as cursor: cursor.execute(sql.strip())
            db=Store(con)
            for category in ('Conferences','Music','Sports','Seminars','Workshops'):
                db.insert('CATEGORIES',dict(parent_category_id=None,category_name=category,description=None,is_active=1))
            con.commit(); click.echo('Fresh schema created. Do not run init-db against an existing populated schema.')
        finally: con.close()

    @app.cli.command('migrate-password-resets')
    def migrate_password_resets():
        con = connection()
        try:
            with con.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM user_tables WHERE table_name='PASSWORD_RESETS'")
                if cursor.fetchone()[0]:
                    click.echo('Password reset table already exists.')
                    return
                sql = (SQL_FOLDER/'003_password_resets.sql').read_text(encoding='utf-8-sig')
                cursor.execute(sql.strip().removesuffix(';'))
            click.echo('Password reset table created.')
        finally:
            con.close()

    @app.cli.command('create-admin')
    @click.option('--email',prompt=True)
    @click.option('--name',prompt=True)
    @click.password_option()
    def create_admin(email,name,password):
        with transaction() as db:
            user=Service(db).register(dict(email=email,full_name=name,password=password,role='Attendee'))
            db.insert('ADMINS',dict(admin_id=user['user_id'],admin_level='SUPER_ADMIN',created_at=now()))
            click.echo('Admin created. Use the separate Admin login section.')

    @app.cli.command('tick')
    def tick():
        with transaction() as db: advance(db)
        click.echo('Expired reservations, waitlist offers and test payment/refund records processed.')
    return app
