#!/usr/bin/env python3
"""Compatibility checks: the same short list of things tried with both Python drivers.

    python checks.py <port> [fbclient library or -] [result.json]

Not a test suite. After a failed check a new connection is opened, so one failure cannot cause the next.
"""
import sys, decimal, datetime, uuid, json

PORT = int(sys.argv[1]); FBCLIENT = sys.argv[2] if len(sys.argv) > 2 else "-"; JSON_OUT = sys.argv[3] if len(sys.argv) > 3 else None
DBDIR = '/var/lib/firebird/data'
out = []
D = decimal.Decimal


def run(driver, con, reconnect):
    cur = con.cursor()

    def q(sql, p=None):
        cur.execute(sql, p or []); return cur.fetchall()

    def rd(x):
        return x.read() if hasattr(x, 'read') else x

    def check(name, fn):
        nonlocal con, cur
        try:
            r = fn(); con.commit()
            out.append((driver, name, 'PASS' if r in (None, True) else 'FAIL', '' if r in (None, True) else str(r)[:120]))
        except Exception as e:  # noqa: BLE001
            # a failure may leave the connection unusable: go on with a new one
            try:
                con.close()
            except Exception:  # noqa: BLE001
                pass
            con = reconnect(); cur = con.cursor()
            out.append((driver, name, 'FAIL', (type(e).__name__ + ': ' + ' '.join(str(e).split()))[:160]))

    def rt(col, typ, val, eq=None):
        def f():
            cur.execute(f'recreate table rt (x {typ})'); con.commit()
            cur.execute('insert into rt values (?)', [val]); con.commit()
            got = rd(q('select x from rt')[0][0])
            ok = eq(got) if eq else got == val
            return True if ok else f'stored {val!r}, read {got!r}'
        check(col, f)

    check('engine version', lambda: out.append((driver, 'server', 'INFO', q("select rdb$get_context('SYSTEM','ENGINE_VERSION') || ', ' || coalesce(rdb$get_context('SYSTEM','WIRE_CRYPT_PLUGIN'),'no encryption') from rdb$database")[0][0])))
    rt('BIGINT parameter', 'bigint', 2**62)
    rt('INT128 parameter, small value', 'int128', 12345, lambda g: int(g) == 12345)
    rt('INT128 parameter, 2**100', 'int128', 2**100, lambda g: int(g) == 2**100)
    rt('NUMERIC(38,6) parameter', 'numeric(38,6)', D('12345678901234567890.123456'))
    rt('DECFLOAT(34) parameter', 'decfloat(34)', D('1.5E+100'))
    rt('BOOLEAN parameter', 'boolean', True)
    rt('DATE and TIMESTAMP parameter', 'timestamp', datetime.datetime(2026, 12, 20, 13, 14, 15))
    rt('VARCHAR UTF8 parameter, non-ASCII', 'varchar(40) character set utf8', 'žluťoučký kůň 日本')
    rt('text BLOB parameter', 'blob sub_type text', 'text blob ' * 1000)
    rt('binary BLOB parameter, ASCII bytes', 'blob sub_type binary', b'abc' * 100)
    rt('binary BLOB parameter, any bytes', 'blob sub_type binary', b'\x00\x01\xff' * 5000)
    rt('VARCHAR OCTETS parameter, any bytes', 'varchar(10) character set octets', b'\x00\x01\xff')

    def tz():
        cur.execute('recreate table rt (x timestamp with time zone)'); con.commit()
        cur.execute("insert into rt values (timestamp '2026-12-20 13:14:15 Europe/Prague')"); con.commit()
        g = q('select x from rt')[0][0]
        return True if getattr(g, 'tzinfo', None) is not None and g.hour == 13 else f'read {g!r}'
    check('TIMESTAMP WITH TIME ZONE read', tz)

    def none_cs():
        cur.execute('recreate table rt (v varchar(40) character set none)'); con.commit()
        cur.execute("insert into rt values ('fifteen chars..')"); con.commit()
        g = q('select v from rt')[0][0]
        return True if g == 'fifteen chars..' else f'read {g!r}'
    check('read VARCHAR CHARACTER SET NONE, UTF8 connection', none_cs)
    check('read a system table text column', lambda: bool(q('select first 1 rdb$field_name from rdb$relation_fields')[0][0].strip()))
    check('read RDB$CONSTRAINT_TYPE', lambda: (cur.execute('recreate table pk (id integer primary key)'), con.commit(), bool(q('select first 1 rdb$constraint_type from rdb$relation_constraints')[0][0].strip()))[2])
    check('temporary BLOB: cast(... as blob)', lambda: rd(q("select cast('temporary' as blob sub_type text) from rdb$database")[0][0]) == 'temporary')

    def many():
        cur.execute('recreate table bulk (id integer, v varchar(20))'); con.commit()
        cur.executemany('insert into bulk values (?, ?)', [(i, f'row {i}') for i in range(2000)]); con.commit()
        return q('select count(*) from bulk')[0][0] == 2000
    check('executemany, 2,000 rows', many)

    def schemas():
        cur.execute('create schema app'); con.commit()
        cur.execute('create table app.orders (id integer primary key, note varchar(20))'); con.commit()
        cur.execute("insert into app.orders values (1, 'in a schema')"); con.commit()
        cur.execute("create procedure app.twice (x integer) returns (y integer) as begin y = x * 2; suspend; end"); con.commit()
        return q('select o.note from app.orders o')[0][0] == 'in a schema' and q('select y from app.twice(21)')[0][0] == 42
    check('Firebird 6 schemas: table and procedure in a schema', schemas)
    check('monitoring tables', lambda: q('select count(*) from mon$attachments')[0][0] >= 1)
    try:
        cur.close()
    except Exception:  # noqa: BLE001
        pass
    return con


import firebirdsql
K = dict(host='127.0.0.1', port=PORT, user='SYSDBA', password='masterkey', charset='UTF8')
db = f'{DBDIR}/chk_a_{uuid.uuid4().hex[:8]}.fdb'
con = firebirdsql.create_database(database=db, **K)
con = run('firebirdsql ' + firebirdsql.__version__, con, lambda: firebirdsql.connect(database=db, **K))
con.drop_database()

import firebird.driver as fd
if FBCLIENT != "-":
    fd.load_api(FBCLIENT)
db = f'{DBDIR}/chk_b_{uuid.uuid4().hex[:8]}.fdb'
con = fd.create_database(f'inet://127.0.0.1:{PORT}/{db}', user='SYSDBA', password='masterkey', charset='UTF8')
con = run('firebird-driver ' + fd.__VERSION__, con, lambda: fd.connect(f'inet://127.0.0.1:{PORT}/{db}', user='SYSDBA', password='masterkey', charset='UTF8'))
con.drop_database()

w = max(len(r[1]) for r in out)
for d, n, s, m in out:
    print(f'{d:22} {n:{w}} {s} {m}')
for d in sorted({r[0] for r in out}):
    print(d, sum(r[0] == d and r[2] == 'PASS' for r in out), 'pass,', sum(r[0] == d and r[2] == 'FAIL' for r in out), 'fail')

if JSON_OUT:
    json.dump([dict(driver=d.split()[0], version=d.split()[1], check=n, status=st, message=m) for d, n, st, m in out], open(JSON_OUT, "w"), indent=1)
