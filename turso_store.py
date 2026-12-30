"""Small transactional HTTPS adapter for Turso Cloud's documented libSQL v2 API.
No credential logging, HTTP redirects, implicit write retries, or local fallback.
"""
from urllib.parse import urlsplit
import base64
import math
import requests

class RemoteDatabaseError(RuntimeError):
    pass

def _base_url(value):
    if value.startswith('libsql://'):
        value = 'https://' + value[len('libsql://'):]
    parsed = urlsplit(value)
    host = parsed.hostname or ''
    if (parsed.scheme != 'https' or not host.endswith('.turso.io')
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.path not in ('','/') or parsed.query or parsed.fragment):
        raise RemoteDatabaseError('Expected a Turso HTTPS database endpoint.')
    return 'https://' + host

def _arg(value):
    if value is None: return {'type':'null'}
    if isinstance(value, int): return {'type':'integer','value':str(value)}
    if isinstance(value, str): return {'type':'text','value':value}
    if isinstance(value, float) and math.isfinite(value): return {'type':'float','value':value}
    if isinstance(value, bytes): return {'type':'blob','base64':base64.b64encode(value).decode('ascii')}
    raise TypeError('Unsupported database parameter type.')

def _decode(value):
    kind=value['type']
    if kind=='null': return None
    if kind=='integer': return int(value['value'])
    if kind=='text': return value['value']
    if kind=='float': return float(value['value'])
    if kind=='blob': return base64.b64decode(value['base64'], validate=True)
    raise RemoteDatabaseError('Unsupported database result type.')

class Result:
    def __init__(self, result):
        names=[c['name'] for c in result['cols']]
        self._rows=iter([dict(zip(names, map(_decode, row), strict=True)) for row in result['rows']])
        self.rowcount=int(result['affected_row_count'])
    def fetchone(self): return next(self._rows, None)
    def fetchall(self): return list(self._rows)
    def __iter__(self): return self._rows

class Connection:
    def __init__(self, url, token):
        self.url=_base_url(url)
        self.initial_url=self.url
        if not token or not isinstance(token, str):
            raise RemoteDatabaseError('Database authentication token required.')
        self.http=requests.Session()
        self.http.headers.update({'Authorization':'Bearer '+token})
        self.baton=None
        self.usable=True
        self.transaction=False

    def _pipeline(self, items, require_open=False):
        if not self.usable: raise RemoteDatabaseError('Database stream unavailable.')
        try:
            response=self.http.post(self.url+'/v2/pipeline',
                json={'baton':self.baton,'requests':items}, timeout=(5,8),
                allow_redirects=False)
            if not 200 <= response.status_code < 300:
                raise RemoteDatabaseError(f'Database request failed (HTTP {response.status_code}).')
            payload=response.json()
            baton=payload['baton']
            if baton is not None and (not isinstance(baton,str) or not baton):
                raise RemoteDatabaseError('Invalid database stream identifier.')
            base=payload.get('base_url')
            if base and baton: self.url=_base_url(base)
            elif not baton: self.url=self.initial_url
            self.baton=baton
            results=payload['results']
            if len(results)!=len(items): raise RemoteDatabaseError('Unexpected database response.')
        except RemoteDatabaseError:
            self.usable=False
            raise
        except (ValueError, TypeError, KeyError, requests.RequestException):
            self.usable=False
            raise RemoteDatabaseError('Database transport or response failed.') from None
        if require_open and not baton:
            self.usable=False
            raise RemoteDatabaseError('Database transaction stream ended unexpectedly.')
        responses=[]
        for item,result in zip(items,results):
            if result.get('type')!='ok':
                code=result.get('error',{}).get('code','')
                # Only expose conventional SQLite/stream error codes, never raw server messages.
                import re
                suffix=f' ({code})' if isinstance(code,str) and re.fullmatch(r'(?:SQLITE|STREAM|HRANA)_[A-Z0-9_]{1,48}',code) else ''
                raise RemoteDatabaseError('Database statement rejected'+suffix+'.')
            if result.get('response',{}).get('type')!=item['type']:
                self.usable=False
                raise RemoteDatabaseError('Invalid database response.')
            responses.append(result['response'])
        return responses

    @staticmethod
    def _statement(sql, args=()):
        return {'type':'execute','stmt':{'sql':sql,'args':[_arg(arg) for arg in args],'want_rows':True}}

    def _request(self, item, require_open=False):
        return self._pipeline([item], require_open)[0]

    def execute(self, sql, args=()):
        response=self._request(self._statement(sql,args), require_open=self.transaction)
        return Result(response['result'])

    def initialize_schema(self, statements):
        self._request({'type':'sequence','sql':';\n'.join(statements)+';'})

    def begin(self):
        # Turso may close an idle non-transactional stream after each pipeline.
        # Start and check foreign-key enforcement on the same transactional stream.
        try:
            responses=self._pipeline([self._statement('PRAGMA foreign_keys=ON'),
                self._statement('BEGIN IMMEDIATE'), self._statement('PRAGMA foreign_keys')],
                require_open=True)
            self.transaction=True
            row=Result(responses[2]['result']).fetchone()
            if not row or row.get('foreign_keys')!=1:
                raise RemoteDatabaseError('Database foreign keys not enabled.')
        except BaseException:
            # If the begin pipeline partially succeeded, explicitly end the stream.
            if self.baton and self.usable:
                self.transaction=True
                try: self.rollback()
                except Exception: pass
            raise

    def commit(self):
        if self.transaction:
            self._request(self._statement('COMMIT'))
            self.transaction=False

    def rollback(self):
        if self.transaction and self.usable:
            try: self._request(self._statement('ROLLBACK'))
            finally: self.transaction=False

    def close(self):
        try:
            if self.usable and self.baton:
                self._request({'type':'close'})
        except RemoteDatabaseError:
            pass
        finally:
            self.usable=False
            self.http.close()
