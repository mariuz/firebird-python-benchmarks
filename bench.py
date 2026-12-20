#!/usr/bin/env python3
"""Speed benchmark of the two Python drivers for Firebird, each used directly through its DB-API.

    python bench.py --port 3050 --json result.json [--fbclient /path/libfbclient.so.2]

firebirdsql (pure Python, speaks the wire protocol itself) against firebird-driver (the official
driver, calls the fbclient library). Every test runs WARMUP times unmeasured, then RUNS times;
the median is reported, in milliseconds.
"""
import argparse, base64, datetime, json, os, platform, statistics, sys, time, uuid

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument('--host', default='127.0.0.1')
p.add_argument('--port', type=int, default=3050)
p.add_argument('--user', default='SYSDBA')
p.add_argument('--password', default='masterkey')
p.add_argument('--dbdir', default='/var/lib/firebird/data', help='directory on the server for the test databases')
p.add_argument('--fbclient', default=None, help='fbclient library for firebird-driver (default: the system one)')
p.add_argument('--runs', type=int, default=5)
p.add_argument('--warmup', type=int, default=1)
p.add_argument('--rows', type=int, default=100000, help='rows fetched')
p.add_argument('--inserts', type=int, default=5000, help='rows inserted with executemany')
p.add_argument('--roundtrips', type=int, default=1000)
p.add_argument('--blob-mb', type=int, default=10)
p.add_argument('--no-crypt', action='store_true', help='ask for no wire encryption (the server must allow it: WireCrypt = Enabled)')
p.add_argument('--wait', type=int, default=0, help='seconds to wait for the server to accept connections')
p.add_argument('--json', default=None)
a = p.parse_args()


class Pure:
    name = 'firebirdsql'

    def __init__(self):
        import firebirdsql
        self.m, self.version = firebirdsql, firebirdsql.__version__
        self.kw = dict(host=a.host, port=a.port, user=a.user, password=a.password, charset='UTF8')
        if a.no_crypt:
            self.kw['wire_crypt'] = False

    def _open(self, fn, db):
        try:
            return fn(database=db, **self.kw)
        except self.m.OperationalError:
            if not a.no_crypt or 'auth_plugin_name' in self.kw:
                raise
            # without encryption firebirdsql 1.5.1 does not fall back to another authentication plugin
            # (KNOWN-ISSUES.md, entry 8): name the older one and try again
            self.kw['auth_plugin_name'] = 'Srp'
            return fn(database=db, **self.kw)

    def create(self, db):
        return self._open(self.m.create_database, db)

    def connect(self, db):
        return self._open(self.m.connect, db)


class Native:
    name = 'firebird-driver'

    def __init__(self):
        import firebird.driver as fd
        if a.fbclient:
            fd.load_api(a.fbclient)
        self.m, self.version = fd, fd.__VERSION__
        if a.no_crypt:
            fd.driver_config.db_defaults.config.value = 'WireCrypt = Disabled'
        self.kw = dict(user=a.user, password=a.password, charset='UTF8')

    def dsn(self, db):
        return f'inet://{a.host}:{a.port}/{db}'

    def create(self, db):
        return self.m.create_database(self.dsn(db), **self.kw)

    def connect(self, db):
        return self.m.connect(self.dsn(db), **self.kw)


def read(x):
    return x.read() if hasattr(x, 'read') else x


def measure(fn):
    for _ in range(a.warmup):
        fn()
    ts = []
    for _ in range(a.runs):
        t = time.perf_counter(); fn(); ts.append((time.perf_counter() - t) * 1000)
    return dict(median=round(statistics.median(ts), 2), min=round(min(ts), 2), max=round(max(ts), 2), runs=a.runs)


def bench(drv):
    db = f'{a.dbdir}/bench_{uuid.uuid4().hex[:10]}.fdb'
    con = drv.create(db)
    cur = con.cursor()
    info = {}
    for key, sql in (('engine', "select rdb$get_context('SYSTEM','ENGINE_VERSION') from rdb$database"),
                     ('wire_crypt', "select rdb$get_context('SYSTEM','WIRE_CRYPT_PLUGIN') from rdb$database")):
        try:
            cur.execute(sql); info[key] = cur.fetchone()[0]; con.commit()
        except Exception:  # noqa: BLE001  (Firebird 3 has no WIRE_CRYPT_PLUGIN variable)
            con.rollback(); info[key] = None
    if drv.name == 'firebird-driver':
        try:
            info['server_version'] = con.info.server_version
        except Exception:  # noqa: BLE001
            pass
    for ddl in ('create table t (id integer, a varchar(50), b bigint, c double precision, d timestamp)',
                'create table ins (id integer, a varchar(50), b bigint, c double precision, d timestamp)',
                'create table bl (id integer, data blob sub_type binary)'):
        cur.execute(ddl); con.commit()
    # the rows to fetch are made on the server, so that making them costs both drivers the same
    cur.execute(f"""execute block as declare i integer = 0; begin
        while (i < {a.rows}) do begin
            insert into t values (:i, 'row number ' || :i, :i * 1000, :i / 3.0, current_timestamp); i = i + 1;
        end end"""); con.commit()
    # ASCII bytes only: firebirdsql 1.5.1 cannot send arbitrary bytes to a Firebird 6 server (see KNOWN-ISSUES.md)
    payload = base64.b64encode(os.urandom(a.blob_mb * 786432))[:a.blob_mb * 1048576]
    now = datetime.datetime(2026, 1, 1, 12, 0, 0)
    rows = [(i, f'row number {i}', i * 1000, i / 3.0, now) for i in range(a.inserts)]

    def t_connect():
        drv.connect(db).close()

    def t_roundtrips():
        for _ in range(a.roundtrips):
            cur.execute('select 1 from rdb$database'); cur.fetchone()
        con.commit()

    def t_fetch():
        cur.execute('select id, a, b, c, d from t'); n = len(cur.fetchall()); con.commit()
        assert n == a.rows, n

    def t_insert():
        cur.executemany('insert into ins values (?, ?, ?, ?, ?)', rows); con.commit()

    def t_blob_write():
        cur.execute('insert into bl values (1, ?)', [payload]); con.commit()

    def t_blob_read():
        cur.execute('select first 1 data from bl'); d = read(cur.fetchone()[0]); con.commit()
        assert len(d) == len(payload), len(d)

    res = {}
    for key, fn in (('connect', t_connect), ('roundtrips', t_roundtrips), ('fetch', t_fetch), ('insert', t_insert),
                    ('blob_write', t_blob_write), ('blob_read', t_blob_read)):
        try:
            res[key] = measure(fn)
            print(f'  {drv.name:16} {key:11} {res[key]["median"]:>10.1f} ms', flush=True)
        except Exception as e:  # noqa: BLE001
            res[key] = dict(error=(type(e).__name__ + ': ' + ' '.join(str(e).split()))[:200])
            print(f'  {drv.name:16} {key:11} FAILED {res[key]["error"]}', flush=True)
            try:
                con.close()
            except Exception:  # noqa: BLE001
                pass
            con = drv.connect(db); cur = con.cursor()
    try:
        cur.close()
    except Exception:  # noqa: BLE001
        pass
    con.drop_database()
    return dict(version=drv.version, info=info, tests=res)


def wait_for_server():
    end, last = time.time() + a.wait, None
    drv = Pure()
    while time.time() < end:
        try:
            drv.create(f'{a.dbdir}/wait_{uuid.uuid4().hex[:8]}.fdb').drop_database(); return
        except Exception as e:  # noqa: BLE001
            last = e; time.sleep(2)
    sys.exit(f'server on port {a.port} did not accept connections: {last}')


if a.wait:
    wait_for_server()
out = dict(
    when=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
    python=platform.python_version(), platform=platform.platform(), cpus=os.cpu_count(),
    params=dict(crypt=not a.no_crypt, runs=a.runs, warmup=a.warmup, rows=a.rows, inserts=a.inserts, roundtrips=a.roundtrips, blob_mb=a.blob_mb),
    drivers={})
for D in (Pure, Native):
    d = D()
    out['drivers'][d.name] = bench(d)
if a.json:
    json.dump(out, open(a.json, 'w'), indent=1)
