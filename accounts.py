"""B6 storage and account API. SQLite for local verification; PostgreSQL via DB-API."""
import hashlib, hmac, ipaddress, json, os, re, secrets, sqlite3, time, uuid
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo
from flask import Blueprint, current_app, g, jsonify, request, session, has_request_context
from itsdangerous import URLSafeTimedSerializer, BadSignature
from werkzeug.security import generate_password_hash, check_password_hash

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS task_owners (owner TEXT PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS user_tasks (owner TEXT NOT NULL, id BIGINT NOT NULL, task TEXT NOT NULL, remind_at TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, PRIMARY KEY(owner,id))",
    "CREATE TABLE IF NOT EXISTS accounts (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, memory_enabled INTEGER NOT NULL DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS account_sessions (token_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, expires BIGINT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS usage (owner TEXT NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(owner,day))",
    "CREATE TABLE IF NOT EXISTS profiles (owner TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(owner,field))",
    "CREATE TABLE IF NOT EXISTS conversations (owner TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL, ts BIGINT NOT NULL, PRIMARY KEY(owner,id))",
    "CREATE TABLE IF NOT EXISTS turns (owner TEXT NOT NULL, conversation TEXT NOT NULL, seq INTEGER NOT NULL, question TEXT NOT NULL, reply TEXT NOT NULL, PRIMARY KEY(owner,conversation,seq), FOREIGN KEY(owner,conversation) REFERENCES conversations(owner,id) ON DELETE CASCADE)",
    "CREATE TABLE IF NOT EXISTS account_access (account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE, role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')), enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)))",
    "CREATE TABLE IF NOT EXISTS provider_usage (day TEXT NOT NULL, provider TEXT NOT NULL, operation TEXT NOT NULL, slot TEXT NOT NULL, status INTEGER NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(day,provider,operation,slot,status))",
    "CREATE TABLE IF NOT EXISTS feedback (id TEXT PRIMARY KEY, day TEXT NOT NULL, rating TEXT NOT NULL CHECK(rating IN ('helpful','not_helpful')))",
    "CREATE TABLE IF NOT EXISTS admin_audit (id TEXT PRIMARY KEY, actor TEXT NOT NULL, target TEXT NOT NULL, action TEXT NOT NULL, ts BIGINT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS turn_details (owner TEXT NOT NULL, conversation TEXT NOT NULL, seq INTEGER NOT NULL, details TEXT NOT NULL, PRIMARY KEY(owner,conversation,seq), FOREIGN KEY(owner,conversation,seq) REFERENCES turns(owner,conversation,seq) ON DELETE CASCADE)",
    "CREATE INDEX IF NOT EXISTS account_sessions_account_idx ON account_sessions(account_id)",
    "CREATE INDEX IF NOT EXISTS conversations_owner_ts_idx ON conversations(owner,ts)",
)

class _QuotaExceeded(Exception):
    def __init__(self, index): self.index=index

class Store:
    def __init__(self, target, postgres=False, guest_only=False, turso_token=None):
        self.target, self.postgres = target, postgres
        self.turso = turso_token is not None
        self._turso_token = turso_token
        if self.turso and (postgres or guest_only or not turso_token):
            raise RuntimeError("Invalid remote database configuration.")
        self.guest_only = guest_only
        if guest_only and postgres:
            raise RuntimeError('Guest-only storage requires dedicated SQLite.')
        if self.turso:
            # Schema is static and idempotent; do not hold a stream transaction across startup DDL.
            with self.connect(read_only=True) as c:
                c.initialize_schema(SCHEMA + (
                    "CREATE TABLE IF NOT EXISTS pad_notes (account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE, notes TEXT NOT NULL)",
                ))
            return
        with self.connect() as c:
            if guest_only:
                # Never open an existing account database for guest-mode writes.
                objects = {r['name'] for r in c.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
                if objects - {'usage'}:
                    raise RuntimeError('Guest-only storage must be a separate quota database.')
            if not self.postgres:
                c.execute('PRAGMA journal_mode=WAL')
            for stmt in SCHEMA:
                if not guest_only or stmt.startswith('CREATE TABLE IF NOT EXISTS usage '):
                    self.run(c, stmt)

    def prune_guest_usage(self, today):
        if not self.guest_only:
            raise RuntimeError('Guest cleanup requires dedicated guest storage.')
        return self.write('DELETE FROM usage WHERE day < ?', (today,))

    @contextmanager
    def connect(self, read_only=False):
        if self.turso:
            from turso_store import Connection
            c = Connection(self.target, self._turso_token)
            try:
                if not read_only: c.begin()
                yield c
                c.commit()
            except BaseException:
                try: c.rollback()
                except Exception: pass
                raise
            finally:
                c.close()
            return
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row
            c = psycopg.connect(self.target, row_factory=dict_row, connect_timeout=5)
        else:
            c = sqlite3.connect(self.target, timeout=10)
            c.row_factory = sqlite3.Row
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('PRAGMA busy_timeout=10000')
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback(); raise
        finally:
            c.close()

    def run(self, c, sql, args=()):
        return c.execute(sql.replace('?', '%s') if self.postgres else sql, args)

    def one(self, sql, args=()):
        with self.connect(read_only=True) as c:
            row = self.run(c, sql, args).fetchone()
            return dict(row) if row else None

    def rows(self, sql, args=()):
        with self.connect(read_only=True) as c:
            return [dict(row) for row in self.run(c, sql, args).fetchall()]

    def write(self, sql, args=()):
        with self.connect() as c:
            return self.run(c, sql, args).rowcount

    def consume_many(self, entries):
        """Reserve all request counters together; none advance on denial."""
        try:
            with self.connect() as c:
                for index,(owner,bucket,limit) in enumerate(entries):
                    if limit <= 0: raise _QuotaExceeded(index)
                    row = self.run(c, 'INSERT INTO usage(owner,day,count) VALUES(?,?,1) ON CONFLICT(owner,day) DO UPDATE SET count=usage.count+1 WHERE usage.count < ? RETURNING count', (owner,bucket,limit)).fetchone()
                    if row is None: raise _QuotaExceeded(index)
            return None
        except _QuotaExceeded as exc:
            return exc.index

    def consume(self, owner, bucket, limit):
        return self.consume_many([(owner,bucket,limit)]) is None

    def create_task(self, owner, name, remind, created, limit=200):
        with self.connect() as c:
            # The owner upsert serializes same-owner creation in both storage engines.
            self.run(c,'INSERT INTO task_owners(owner) VALUES(?) ON CONFLICT(owner) DO UPDATE SET owner=excluded.owner',(owner,))
            n=self.run(c,'SELECT COUNT(*) AS n FROM user_tasks WHERE owner=?',(owner,)).fetchone()['n']
            if n>=limit: return None
            for _ in range(5):
                task_id=secrets.randbelow(2**52-1)+1
                inserted=self.run(c,'INSERT INTO user_tasks(owner,id,task,remind_at,created) VALUES(?,?,?,?,?) ON CONFLICT(owner,id) DO NOTHING',(owner,task_id,name,remind,created)).rowcount
                if inserted: return task_id
            raise RuntimeError('Could not allocate task ID.')

    def save_turn(self, owner, cid, question, reply, details=None):
        with self.connect() as c:
            self.run(c, 'INSERT INTO conversations(owner,id,title,ts) VALUES(?,?,?,?) ON CONFLICT(owner,id) DO UPDATE SET ts=excluded.ts', (owner,cid,question[:80],int(time.time()*1000)))
            # The upsert locks the conversation until this transaction commits.
            self.run(c, 'INSERT INTO turns(owner,conversation,seq,question,reply) SELECT ?,?,COALESCE(MAX(seq),0)+1,?,? FROM turns WHERE owner=? AND conversation=?', (owner,cid,question[:12000],reply[:16000],owner,cid))
            if details:
                encoded=json.dumps(details,ensure_ascii=False,allow_nan=False)
                if len(encoded)<=100000:
                    self.run(c,'INSERT INTO turn_details(owner,conversation,seq,details) SELECT ?,?,MAX(seq),? FROM turns WHERE owner=? AND conversation=?',(owner,cid,encoded,owner,cid))

    def history(self, owner, cid, limit=200, details=False):
        turns=self.rows('SELECT t.question,t.reply,d.details FROM turns t LEFT JOIN turn_details d ON d.owner=t.owner AND d.conversation=t.conversation AND d.seq=t.seq WHERE t.owner=? AND t.conversation=? ORDER BY t.seq DESC LIMIT ?', (owner,cid,limit))
        messages=[]
        for t in reversed(turns):
            messages.append({'role':'user','content':t['question']})
            item={'role':'assistant','content':t['reply']}
            if details and t['details']:
                try:item.update(json.loads(t['details']))
                except (ValueError,TypeError):pass
            messages.append(item)
        return messages

    def update_widget(self, owner, cid, token, kind, data):
        with self.connect() as c:
            rows=self.run(c,'SELECT seq,details FROM turn_details WHERE owner=? AND conversation=? ORDER BY seq DESC LIMIT 200',(owner,cid)).fetchall()
            for row in rows:
                details=json.loads(row['details'])
                if details.get('feedback_token')==token and details.get('widget_type')==kind:
                    details['widget_data']=data
                    encoded=json.dumps(details,ensure_ascii=False,allow_nan=False)
                    if len(encoded)<=100000:self.run(c,'UPDATE turn_details SET details=? WHERE owner=? AND conversation=? AND seq=?',(encoded,owner,cid,row['seq']))
                    break

    def profile(self, owner):
        return {r['field']:r['value'] for r in self.rows('SELECT field,value FROM profiles WHERE owner=?',(owner,))}

    def save_profile(self, owner, data):
        with self.connect() as c:
            for k,v in data.items():
                self.run(c,'INSERT INTO profiles(owner,field,value) VALUES(?,?,?) ON CONFLICT(owner,field) DO UPDATE SET value=excluded.value',(owner,k,v))

bp = Blueprint('accounts', __name__)
DUMMY_HASH = generate_password_hash(secrets.token_hex(16))

def store(): return current_app.config.get('PANDA_STORE')
def account(): return getattr(g,'panda_account',None)
def day(): return datetime.now(ZoneInfo('Asia/Kolkata')).strftime('%Y-%m-%d')
def digest(value): return hashlib.sha256(value.encode()).hexdigest()
def guest_limit(): return max(1,int(current_app.config.get('PANDA_GUEST_LIMIT',10)))
def user_limit(): return max(1,int(current_app.config.get('PANDA_USER_LIMIT',30)))
def admin_limit(): return max(1,int(current_app.config.get('PANDA_ADMIN_LIMIT',100)))
def verified_ip_question_owner(today):
    """Opt-in only after the deployment verifies WSGI peer IP is the real client."""
    if not current_app.config.get("PANDA_VERIFIED_CLIENT_IP"):
        return None
    try:
        ip = ipaddress.ip_address(request.remote_addr or "")
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
    except ValueError:
        return None
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode()
    tag = hmac.new(key, (today + ":" + ip.compressed).encode(), hashlib.sha256).hexdigest()
    return "guest-ip-questions:" + tag


def current_question_limit():
    if not account(): return guest_limit()
    return admin_limit() if account().get('role')=='admin' else user_limit()
def password_minimum(): return max(15,int(current_app.config.get('PANDA_PASSWORD_MIN',15)))
def payload():
    body=request.get_json(silent=True)
    return body if isinstance(body,dict) else {}
def error(message,status): return jsonify(error=message),status

def init_accounts(app, db=None):
    app.config['PANDA_STORE']=db
    app.register_blueprint(bp)
    secondary_routes = {'/mail/generate','/study/ask','/study/summarize','/orator/generate','/discover-media','/charts/render','/maps/resolve','/weather','/news'}
    @app.before_request
    def identity_and_limits():
        if request.method in ('POST','PUT','PATCH','DELETE'):
            origin=request.headers.get('Origin')
            allowed=current_app.config.get('PANDA_PUBLIC_ORIGIN',request.host_url.rstrip('/'))
            # Partitioned cookies use SameSite=None: require the app's exact Origin on writes.
            if origin != allowed and (origin is not None or current_app.config.get('SESSION_COOKIE_PARTITIONED')):
                return error('Cross-origin write rejected.',403)
            if request.headers.get('Sec-Fetch-Site')=='cross-site': return error('Cross-site write rejected.',403)
        if not store():
            if current_app.config.get('PANDA_REQUIRE_AUTH'): return error('Account service unavailable.',503)
            return
        try:
            if current_app.config.get('PANDA_GUEST_ONLY'):
                # Drop pre-existing account cookies and any old profile/cache fields.
                now = int(time.time())
                issued = session.get('guest_only_issued')
                if (not isinstance(issued, int) or not 0 <= now-issued < 86400
                        or set(session) - {'guest_only_issued', 'uid'}):
                    session.clear()
                    session['guest_only_issued'] = now
                guest_id()
                if request.endpoint in ('accounts.status', 'chat'):
                    today = day()
                    store().prune_guest_usage(today)
                    if request.endpoint == 'chat':
                        key = current_app.secret_key
                        if isinstance(key, str): key = key.encode()
                        ip_hash = hmac.new(key, (today + ':' + (request.remote_addr or 'unknown')).encode(), hashlib.sha256).hexdigest()
                        denied = store().consume_many([
                            ('guest-resource:'+ip_hash, today, max(1,int(current_app.config.get('PANDA_GUEST_IP_LIMIT',100)))),
                            (actor_id(), today, guest_limit()),
                        ])
                        if denied is not None: return error('Daily guest request limit reached.',429)
                return
            token=session.get('account_token')
            if token and isinstance(token,str):
                g.panda_account=store().one("SELECT a.id,a.username,a.memory_enabled,COALESCE(r.role,'user') AS role FROM account_sessions s JOIN accounts a ON a.id=s.account_id LEFT JOIN account_access r ON r.account_id=a.id WHERE s.token_hash=? AND s.expires>? AND COALESCE(r.enabled,1)=1",(digest(token),int(time.time())))
                if not account():
                    session.pop('account_token',None)
                    session.permanent=False
                    if request.path in ('/chat','/upload') and request.method=='POST':
                        return error('Your session expired. Please sign in again.',401)
            primary=request.path in ('/chat','/upload') and request.method=='POST'
            secondary=request.path in secondary_routes and request.method in ('GET','POST')
            if primary or secondary:
                owner=actor_id()
                # Keep automatic widgets separate from questions; cap aggregate resource use too.
                bucket=day() if primary else ('widget:'+request.path+':'+day() if request.path in ('/weather','/news') else 'secondary:'+day())
                limit=max(30,current_question_limit()) if request.path in ('/weather','/news') else current_question_limit()
                entries=[(owner,bucket,limit)]
                if not account():
                    ip_owner='guest-resource:'+digest(request.remote_addr or 'unknown')
                    entries.insert(0,(ip_owner,day(),max(1,int(current_app.config.get('PANDA_GUEST_IP_LIMIT',100)))))
                    question_owner = verified_ip_question_owner(day()) if primary else None
                    if question_owner:
                        entries.insert(0,(question_owner,day(),max(1,int(current_app.config.get('PANDA_GUEST_IP_QUESTION_LIMIT',50)))))
                denied=store().consume_many(entries)
                if denied is not None:
                    if not account() and denied < len(entries)-1:
                        return error('Guest request limit reached. Try again tomorrow.',429)
                    return error('Daily question limit reached. Try again tomorrow.' if primary else 'Daily auxiliary feature limit reached. Try again tomorrow.',429)
        except Exception:
            return error('Account storage temporarily unavailable.',503)
    @app.after_request
    def persist_response(response):
        if current_app.config.get('PANDA_GUEST_ONLY'): return response
        if not store() or response.status_code!=200 or request.method!='POST':return response
        if request.path in ('/maps/resolve','/charts/render') and account():
            body=payload();token=body.get('feedback_token');cid=body.get('session_id')
            if isinstance(token,str) and len(token)<=1024 and isinstance(cid,str) and re.fullmatch(r'[\w-]{1,128}',cid):
                try:
                    claims=feedback_signer().loads(token,max_age=7*86400)
                    if claims.get('owner')==actor_id():store().update_widget(account()['id'],cid,token,'map' if request.path=='/maps/resolve' else 'chart',response.get_json(silent=True))
                except Exception:pass
            return response
        if request.path not in ('/chat','/upload'):return response
        data=response.get_json(silent=True) or {}
        if not isinstance(data.get('reply'),str):return response
        owner=actor_id()
        data['feedback_token']=feedback_signer().dumps({'owner':owner,'id':str(uuid.uuid4())})
        if account():
            body=payload() if request.path=='/chat' else request.form
            cid=body.get('session_id','default'); question=body.get('message') if request.path=='/chat' else body.get('question','Summarize this file')
            if isinstance(cid,str) and re.fullmatch(r'[\w-]{1,128}',cid) and isinstance(question,str):
                details={k:data[k] for k in ('sources','searched','file_type','widget_type','widget_data','feedback_token') if k in data}
                details['live']=body.get('search_mode')=='live'
                try: store().save_turn(account()['id'],cid,question,data['reply'],details)
                except Exception: data['history_warning']='Answer returned, but chat history could not be saved.'
        return jsonify(data)


def guest_id():
    try: uuid.UUID(str(session.get('uid','')))
    except (ValueError,TypeError): session['uid']=str(uuid.uuid4())
    return session['uid']

def sign_in(uid):
    if isinstance(session.get('account_token'),str): store().write('DELETE FROM account_sessions WHERE token_hash=?',(digest(session['account_token']),))
    token=secrets.token_urlsafe(32)
    store().write('INSERT INTO account_sessions(token_hash,account_id,expires) VALUES(?,?,?)',(digest(token),uid,int(time.time())+7*86400))
    session['account_token']=token
    session.permanent=True

@bp.errorhandler(Exception)
def account_error(exc):
    return error('Account operation unavailable. Please try again.',503)

@bp.before_request
def available():
    if not store(): return error('Account database is not configured.',503)

@bp.after_request
def private_account_response(response):
    response.headers["Cache-Control"] = "no-store, private"
    return response


@bp.get('/account/status')
def status():
    owner='user:'+account()['id'] if account() else 'guest:'+guest_id()
    row=store().one('SELECT count FROM usage WHERE owner=? AND day=?',(owner,day()))
    if current_app.config.get('PANDA_GUEST_ONLY'):
        return jsonify(user=None, guest_only=True, used=row['count'] if row else 0, limit=guest_limit(), guest_limit=guest_limit())
    return jsonify(user=account(),used=row['count'] if row else 0,limit=current_question_limit(),guest_limit=guest_limit(),user_limit=user_limit(),admin_limit=admin_limit(),password_min=password_minimum(),
                   persistent_accounts=bool(store().turso or store().postgres))

@bp.post('/account/register')
def register():
    if account(): return error('Log out first.',409)
    body=payload(); username=body.get('username',''); password=body.get('password','')
    if not isinstance(username,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{3,32}',username) or not isinstance(password,str) or not password_minimum()<=len(password)<=128: return error(f'Use a 3–32 character username and a {password_minimum()}–128 character password.',400)
    if not store().consume('registration:'+digest(request.remote_addr or 'unknown'),day(),10): return error('Registration limit reached.',429)
    uid=str(uuid.uuid4()); username=username.lower()
    if not store().write('INSERT INTO accounts(id,username,password_hash) VALUES(?,?,?) ON CONFLICT(username) DO NOTHING',(uid,username,generate_password_hash(password))): return error('Username unavailable.',409)
    sign_in(uid); return jsonify(ok=True),201

@bp.post('/account/login')
def login():
    if account(): return error('Log out first.',409)
    body=payload(); name=body.get('username',''); password=body.get('password','')
    if not isinstance(name,str) or not isinstance(password,str) or len(name)>32 or len(password)>128: return error('Invalid credentials.',401)
    bucket=str(int(time.time())//900)
    if not store().consume('login:'+digest(request.remote_addr or 'unknown'),bucket,20): return error('Too many login attempts. Try later.',429)
    row=store().one('SELECT a.id,a.password_hash,COALESCE(r.enabled,1) AS enabled FROM accounts a LEFT JOIN account_access r ON r.account_id=a.id WHERE a.username=?',(name.lower(),))
    valid=check_password_hash(row['password_hash'] if row else DUMMY_HASH,password)
    if not row or not valid or not row['enabled']: return error('Invalid credentials.',401)
    sign_in(row['id']); return jsonify(ok=True)

@bp.post('/account/logout')
def logout():
    token=session.pop('account_token',None)
    session.permanent=False
    if isinstance(token,str): store().write('DELETE FROM account_sessions WHERE token_hash=?',(digest(token),))
    return jsonify(ok=True)

@bp.get('/account/conversations')
def conversations():
    if not account(): return error('Login required.',401)
    q=request.args.get('q','')[:100].lower(); owner=account()['id']
    rows=store().rows('SELECT id,title,ts FROM conversations WHERE owner=? ORDER BY ts DESC LIMIT 200',(owner,))
    return jsonify(conversations=[r for r in rows if q in r['title'].lower()])

@bp.get('/account/conversations/<cid>')
def history(cid):
    if not account(): return error('Login required.',401)
    if not store().one('SELECT id FROM conversations WHERE owner=? AND id=?',(account()['id'],cid)): return error('Conversation not found.',404)
    return jsonify(messages=store().history(account()['id'],cid,details=True))

@bp.route('/account/conversations/<cid>',methods=['PATCH','DELETE'])
def change_conversation(cid):
    if not account(): return error('Login required.',401)
    owner=account()['id']
    if request.method=='DELETE': count=store().write('DELETE FROM conversations WHERE owner=? AND id=?',(owner,cid))
    else:
        title=payload().get('title')
        if not isinstance(title,str) or not 1<=len(title.strip())<=100: return error('Invalid title.',400)
        count=store().write('UPDATE conversations SET title=? WHERE owner=? AND id=?',(title.strip(),owner,cid))
    return jsonify(ok=True) if count else error('Conversation not found.',404)

@bp.post('/account/memory')
def memory_setting():
    if not account(): return error('Login required.',401)
    enabled=payload().get('enabled')
    if not isinstance(enabled,bool): return error('Invalid memory setting.',400)
    store().write('UPDATE accounts SET memory_enabled=? WHERE id=?',(int(enabled),account()['id']))
    return jsonify(ok=True)


def actor_id():
    return 'user:'+account()['id'] if account() else 'guest:'+guest_id()

def feedback_signer():
    return URLSafeTimedSerializer(current_app.secret_key,salt='panda-feedback-v1')

@bp.post('/account/feedback')
def feedback():
    body=payload();rating=body.get('rating');token=body.get('token')
    if rating not in ('helpful','not_helpful') or not isinstance(token,str) or len(token)>1024:return error('Invalid feedback.',400)
    try:
        claims=feedback_signer().loads(token,max_age=7*86400)
        if claims['owner']!=actor_id():return error('Feedback does not belong to this session.',403)
        fid=str(uuid.UUID(claims['id']))
    except (BadSignature,ValueError,KeyError,TypeError):return error('Invalid or expired feedback.',400)
    store().write('INSERT INTO feedback(id,day,rating) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET rating=excluded.rating',(fid,day(),rating))
    return jsonify(ok=True)


def track_http(provider, operation, call, *args, slot='-', **kwargs):
    """Count tracked HTTP attempts, not payloads, secrets, vendor credits or answer quality."""
    status=0
    try:
        response=call(*args,**kwargs)
        code=getattr(response,'status_code',0)
        status=code if isinstance(code,int) else 0
        return response
    finally:
        if has_request_context():
            try:
                if store():store().write('INSERT INTO provider_usage(day,provider,operation,slot,status,count) VALUES(?,?,?,?,?,1) ON CONFLICT(day,provider,operation,slot,status) DO UPDATE SET count=provider_usage.count+1',(day(),provider,operation,slot,status))
            except Exception:
                # Telemetry must never block an answer or change provider fallback.
                pass


def admin_allowed():return bool(account() and account().get('role')=='admin')

@bp.get('/admin/overview')
def admin_overview():
    if not admin_allowed():return error('Admin access required.',403)
    db=store();today=day();month=today[:7]
    users=db.rows("SELECT a.id,a.username,COALESCE(r.role,'user') AS role,COALESCE(r.enabled,1) AS enabled FROM accounts a LEFT JOIN account_access r ON r.account_id=a.id ORDER BY a.username LIMIT 200")
    counts=db.one('SELECT COUNT(*) AS total FROM accounts')
    active=db.one('SELECT COUNT(*) AS total FROM accounts a LEFT JOIN account_access r ON r.account_id=a.id WHERE COALESCE(r.enabled,1)=1')
    guests=db.one('SELECT COUNT(*) AS total FROM usage WHERE day=? AND owner LIKE ?',(today,'guest:%'))
    providers=db.rows('SELECT provider,operation,slot,SUM(count) AS monthly,SUM(CASE WHEN day=? THEN count ELSE 0 END) AS daily,SUM(CASE WHEN status>=200 AND status<300 THEN count ELSE 0 END) AS success,SUM(CASE WHEN status<200 OR status>=300 THEN count ELSE 0 END) AS failure FROM provider_usage WHERE substr(day,1,7)=? GROUP BY provider,operation,slot ORDER BY provider,operation,slot',(today,month))
    ratings=db.rows('SELECT rating,COUNT(*) AS total FROM feedback WHERE substr(day,1,7)=? GROUP BY rating',(month,))
    return jsonify(day=today,month=month,total_users=counts['total'],active_users=active['total'],guest_sessions_today=guests['total'],users=users,providers=providers,feedback=ratings)

@bp.patch('/admin/users/<uid>')
def admin_account_status(uid):
    if not admin_allowed():return error('Admin access required.',403)
    enabled=payload().get('enabled')
    if not isinstance(enabled,bool):return error('Invalid account state.',400)
    db=store()
    with db.connect() as c:
        row=db.run(c,"SELECT a.id,COALESCE(r.role,'user') AS role FROM accounts a LEFT JOIN account_access r ON r.account_id=a.id WHERE a.id=?",(uid,)).fetchone()
        if not row:return error('Account not found.',404)
        if uid==account()['id'] or row['role']=='admin':return error('Admin accounts cannot be changed here.',403)
        db.run(c,"INSERT INTO account_access(account_id,role,enabled) VALUES(?,'user',?) ON CONFLICT(account_id) DO UPDATE SET enabled=excluded.enabled WHERE account_access.role='user'",(uid,int(enabled)))
        if not enabled:db.run(c,'DELETE FROM account_sessions WHERE account_id=?',(uid,))
        db.run(c,'INSERT INTO admin_audit(id,actor,target,action,ts) VALUES(?,?,?,?,?)',(str(uuid.uuid4()),account()['id'],uid,'enable' if enabled else 'disable',int(time.time())))
    return jsonify(ok=True)
