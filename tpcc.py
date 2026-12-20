#!/usr/bin/env python3
"""An OLTP benchmark in the style of TPC-C, run with each Python driver for Firebird.

    python tpcc.py --port 3050 --json result.json [--fbclient /path/libfbclient.so.2]

It follows the TPC-C design: nine tables and the five transactions (New-Order 45%, Payment 43%,
Order-Status, Delivery and Stock-Level 4% each) with the standard statement flow. It is NOT a TPC-C
result and must not be compared with one: one warehouse scaled down, one terminal, no think time,
nothing audited. What it gives is how many business transactions one Python connection gets through
with each driver, on the same data with the same sequence of transactions.
"""
import argparse, datetime, decimal, json, os, platform, random, statistics, sys, time, uuid

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument('--host', default='127.0.0.1')
p.add_argument('--port', type=int, default=3050)
p.add_argument('--user', default='SYSDBA')
p.add_argument('--password', default='masterkey')
p.add_argument('--dbdir', default='/var/lib/firebird/data')
p.add_argument('--fbclient', default=None)
p.add_argument('--seconds', type=float, default=30, help='measured time for each driver')
p.add_argument('--warmup', type=float, default=5, help='seconds run before measuring')
p.add_argument('--districts', type=int, default=10)
p.add_argument('--customers', type=int, default=300, help='per district (TPC-C: 3,000)')
p.add_argument('--items', type=int, default=10000, help='TPC-C: 100,000')
p.add_argument('--seed', type=int, default=2026)
p.add_argument('--no-prepare', action='store_true', help='do not keep prepared statements')
p.add_argument('--json', default=None)
a = p.parse_args()
D = decimal.Decimal
W = 1


class Pure:
    name = 'firebirdsql'

    def __init__(self):
        import firebirdsql
        self.m, self.version = firebirdsql, firebirdsql.__version__
        self.kw = dict(host=a.host, port=a.port, user=a.user, password=a.password, charset='UTF8')

    def create(self, db):
        return self.m.create_database(database=db, **self.kw)

    def prepare(self, cur, sql):
        return cur.prep(sql)


class Native:
    name = 'firebird-driver'

    def __init__(self):
        import firebird.driver as fd
        if a.fbclient:
            fd.load_api(a.fbclient)
        self.m, self.version = fd, fd.__VERSION__

    def create(self, db):
        return self.m.create_database(f'inet://{a.host}:{a.port}/{db}', user=a.user, password=a.password, charset='UTF8')

    def prepare(self, cur, sql):
        return cur.prepare(sql)


DDL = """
create table warehouse (w_id integer not null primary key, w_name varchar(10), w_tax numeric(4,4), w_ytd numeric(12,2))
create table district (d_w_id integer not null, d_id integer not null, d_name varchar(10), d_tax numeric(4,4), d_ytd numeric(12,2), d_next_o_id integer, primary key (d_w_id, d_id))
create table customer (c_w_id integer not null, c_d_id integer not null, c_id integer not null, c_first varchar(16), c_last varchar(16), c_credit char(2), c_discount numeric(4,4), c_balance numeric(12,2), c_ytd_payment numeric(12,2), c_payment_cnt integer, c_delivery_cnt integer, c_data varchar(500), primary key (c_w_id, c_d_id, c_id))
create index customer_last on customer (c_w_id, c_d_id, c_last)
create table history (h_c_id integer, h_c_d_id integer, h_c_w_id integer, h_d_id integer, h_w_id integer, h_date timestamp, h_amount numeric(6,2), h_data varchar(24))
create table orders (o_w_id integer not null, o_d_id integer not null, o_id integer not null, o_c_id integer, o_entry_d timestamp, o_carrier_id integer, o_ol_cnt integer, o_all_local integer, primary key (o_w_id, o_d_id, o_id))
create index orders_customer on orders (o_w_id, o_d_id, o_c_id, o_id)
create table new_order (no_w_id integer not null, no_d_id integer not null, no_o_id integer not null, primary key (no_w_id, no_d_id, no_o_id))
create table order_line (ol_w_id integer not null, ol_d_id integer not null, ol_o_id integer not null, ol_number integer not null, ol_i_id integer, ol_supply_w_id integer, ol_delivery_d timestamp, ol_quantity integer, ol_amount numeric(6,2), ol_dist_info char(24), primary key (ol_w_id, ol_d_id, ol_o_id, ol_number))
create table item (i_id integer not null primary key, i_name varchar(24), i_price numeric(5,2), i_data varchar(50))
create table stock (s_w_id integer not null, s_i_id integer not null, s_quantity integer, s_ytd integer, s_order_cnt integer, s_remote_cnt integer, s_dist_info char(24), s_data varchar(50), primary key (s_w_id, s_i_id))
""".strip().split('\n')


def load(con, cur):
    """The data is made on the server, so loading costs both drivers the same and is not measured."""
    for ddl in DDL:
        cur.execute(ddl); con.commit()
    c, n = a.customers, a.items
    cur.execute(f"""execute block as
        declare i integer; declare d integer; declare o integer; declare l integer; declare cnt integer;
    begin
        insert into warehouse values ({W}, 'W one', 0.0750, 300000);
        i = 1;
        while (i <= {n}) do begin
            insert into item values (:i, 'item ' || :i, 1 + mod(:i * 37, 9900) / 100.00, 'data of item ' || :i);
            insert into stock values ({W}, :i, 10 + mod(:i * 13, 91), 0, 0, 0, 'dist info ' || :i, 'stock data ' || :i);
            i = i + 1;
        end
        d = 1;
        while (d <= {a.districts}) do begin
            insert into district values ({W}, :d, 'dist ' || :d, 0.0500 + :d / 1000.0000, 30000, {c} + 1);
            i = 1;
            while (i <= {c}) do begin
                insert into customer values ({W}, :d, :i, 'first ' || :i, 'LAST' || mod(:i, 100), iif(mod(:i, 10) = 0, 'BC', 'GC'),
                    mod(:i, 50) / 100.0000, -10, 10, 1, 0, rpad('customer data ', 300, 'x'));
                insert into history values (:i, :d, {W}, :d, {W}, current_timestamp, 10, 'initial');
                i = i + 1;
            end
            o = 1;
            while (o <= {c}) do begin
                cnt = 5 + mod(:o, 11);
                insert into orders values ({W}, :d, :o, 1 + mod(:o * 7, {c}), current_timestamp, iif(:o > {c} * 7 / 10, null, 1 + mod(:o, 10)), :cnt, 1);
                if (o > {c} * 7 / 10) then insert into new_order values ({W}, :d, :o);
                l = 1;
                while (l <= cnt) do begin
                    insert into order_line values ({W}, :d, :o, :l, 1 + mod(:o * 31 + :l * 17, {n}), {W},
                        iif(:o > {c} * 7 / 10, null, current_timestamp), 5, iif(:o > {c} * 7 / 10, 12.34, 0), 'dist');
                    l = l + 1;
                end
                o = o + 1;
            end
            d = d + 1;
        end
    end"""); con.commit()


def run(drv):
    db = f'{a.dbdir}/tpcc_{uuid.uuid4().hex[:10]}.fdb'
    con = drv.create(db)
    cur = con.cursor()
    try:
        load(con, cur)
    except Exception:
        con.rollback(); cur.close(); con.drop_database(); raise
    rnd = random.Random(a.seed)
    cache = {}

    def x(sql, params=()):
        if a.no_prepare:
            cur.execute(sql, list(params))
        else:
            st = cache.get(sql)
            if st is None:
                st = cache[sql] = drv.prepare(cur, sql)
            cur.execute(st, list(params))
        return cur

    def customer(d):
        if rnd.random() < 0.6:                                  # 60% by last name: the middle one of those found
            rows = x('select c_id from customer where c_w_id = ? and c_d_id = ? and c_last = ? order by c_first',
                     (W, d, f'LAST{rnd.randrange(100)}')).fetchall()
            return rows[len(rows) // 2][0]
        return rnd.randint(1, a.customers)

    def new_order():
        d, c, n = rnd.randint(1, a.districts), rnd.randint(1, a.customers), rnd.randint(5, 15)
        bad = rnd.random() < 0.01                               # 1% name an item that does not exist and roll back
        x('select w_tax from warehouse where w_id = ?', (W,)).fetchone()
        d_tax, o_id = x('select d_tax, d_next_o_id from district where d_w_id = ? and d_id = ?', (W, d)).fetchone()
        x('update district set d_next_o_id = ? where d_w_id = ? and d_id = ?', (o_id + 1, W, d))
        x('select c_discount, c_last, c_credit from customer where c_w_id = ? and c_d_id = ? and c_id = ?', (W, d, c)).fetchone()
        x('insert into orders values (?, ?, ?, ?, current_timestamp, null, ?, 1)', (W, d, o_id, c, n))
        x('insert into new_order values (?, ?, ?)', (W, d, o_id))
        for line in range(1, n + 1):
            i = a.items + 1 if bad and line == n else rnd.randint(1, a.items)
            row = x('select i_price, i_name, i_data from item where i_id = ?', (i,)).fetchone()
            if row is None:
                con.rollback(); return False
            qty = rnd.randint(1, 10)
            s_q = x('select s_quantity, s_dist_info, s_data from stock where s_w_id = ? and s_i_id = ?', (W, i)).fetchone()[0]
            x('update stock set s_quantity = ?, s_ytd = s_ytd + ?, s_order_cnt = s_order_cnt + 1 where s_w_id = ? and s_i_id = ?',
              (s_q - qty if s_q - qty >= 10 else s_q - qty + 91, qty, W, i))
            x('insert into order_line values (?, ?, ?, ?, ?, ?, null, ?, ?, ?)', (W, d, o_id, line, i, W, qty, row[0] * qty, 'dist'))
        con.commit(); return True

    def payment():
        d = rnd.randint(1, a.districts); amount = D(rnd.randint(100, 500000)) / 100
        x('update warehouse set w_ytd = w_ytd + ? where w_id = ?', (amount, W))
        x('select w_name from warehouse where w_id = ?', (W,)).fetchone()
        x('update district set d_ytd = d_ytd + ? where d_w_id = ? and d_id = ?', (amount, W, d))
        x('select d_name from district where d_w_id = ? and d_id = ?', (W, d)).fetchone()
        c = customer(d)
        x('select c_first, c_last, c_credit, c_balance from customer where c_w_id = ? and c_d_id = ? and c_id = ?', (W, d, c)).fetchone()
        x('update customer set c_balance = c_balance - ?, c_ytd_payment = c_ytd_payment + ?, c_payment_cnt = c_payment_cnt + 1 '
          'where c_w_id = ? and c_d_id = ? and c_id = ?', (amount, amount, W, d, c))
        x('insert into history values (?, ?, ?, ?, ?, current_timestamp, ?, ?)', (c, d, W, d, W, amount, 'payment'))
        con.commit(); return True

    def order_status():
        d = rnd.randint(1, a.districts); c = customer(d)
        x('select c_balance, c_first, c_last from customer where c_w_id = ? and c_d_id = ? and c_id = ?', (W, d, c)).fetchone()
        o = x('select first 1 o_id, o_entry_d, o_carrier_id from orders where o_w_id = ? and o_d_id = ? and o_c_id = ? order by o_id desc',
              (W, d, c)).fetchone()
        if o:
            x('select ol_i_id, ol_supply_w_id, ol_quantity, ol_amount, ol_delivery_d from order_line '
              'where ol_w_id = ? and ol_d_id = ? and ol_o_id = ?', (W, d, o[0])).fetchall()
        con.commit(); return True

    def delivery():
        carrier = rnd.randint(1, 10)
        for d in range(1, a.districts + 1):
            row = x('select first 1 no_o_id from new_order where no_w_id = ? and no_d_id = ? order by no_o_id', (W, d)).fetchone()
            if row is None:
                continue
            o = row[0]
            x('delete from new_order where no_w_id = ? and no_d_id = ? and no_o_id = ?', (W, d, o))
            c = x('select o_c_id from orders where o_w_id = ? and o_d_id = ? and o_id = ?', (W, d, o)).fetchone()[0]
            x('update orders set o_carrier_id = ? where o_w_id = ? and o_d_id = ? and o_id = ?', (carrier, W, d, o))
            x('update order_line set ol_delivery_d = current_timestamp where ol_w_id = ? and ol_d_id = ? and ol_o_id = ?', (W, d, o))
            total = x('select sum(ol_amount) from order_line where ol_w_id = ? and ol_d_id = ? and ol_o_id = ?', (W, d, o)).fetchone()[0]
            x('update customer set c_balance = c_balance + ?, c_delivery_cnt = c_delivery_cnt + 1 where c_w_id = ? and c_d_id = ? and c_id = ?',
              (total or 0, W, d, c))
        con.commit(); return True

    def stock_level():
        d = rnd.randint(1, a.districts)
        nxt = x('select d_next_o_id from district where d_w_id = ? and d_id = ?', (W, d)).fetchone()[0]
        x('select count(distinct s_i_id) from order_line join stock on s_w_id = ol_w_id and s_i_id = ol_i_id '
          'where ol_w_id = ? and ol_d_id = ? and ol_o_id >= ? and ol_o_id < ? and s_quantity < ?', (W, d, nxt - 20, nxt, rnd.randint(10, 20))).fetchone()
        con.commit(); return True

    mix = [(0.45, 'new_order', new_order), (0.88, 'payment', payment), (0.92, 'order_status', order_status),
           (0.96, 'delivery', delivery), (1.01, 'stock_level', stock_level)]

    def one():
        r = rnd.random()
        name, fn = next((n, f) for lim, n, f in mix if r < lim)
        t = time.perf_counter(); ok = fn()
        return name, (time.perf_counter() - t) * 1000, ok

    end = time.perf_counter() + a.warmup
    while time.perf_counter() < end:
        one()
    lat, rollbacks = {n: [] for _, n, _ in mix}, 0
    start = time.perf_counter(); end = start + a.seconds
    while time.perf_counter() < end:
        name, ms, ok = one()
        lat[name].append(ms); rollbacks += not ok
    took = time.perf_counter() - start
    total = sum(len(v) for v in lat.values())
    res = dict(version=drv.version, seconds=round(took, 2), transactions=total, rollbacks=rollbacks,
               tpm=round(total * 60 / took), new_orders_per_minute=round((len(lat['new_order'])) * 60 / took),
               tx={n: dict(count=len(v), median=round(statistics.median(v), 2), p95=round(sorted(v)[int(len(v) * 0.95)], 2)) for n, v in lat.items() if v})
    print(f'  {drv.name:16} {res["new_orders_per_minute"]:>7,} new orders/min  {res["tpm"]:>7,} transactions/min', flush=True)
    cache.clear()
    try:
        cur.close()
    except Exception:  # noqa: BLE001
        pass
    con.drop_database()
    return res


out = dict(when=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), python=platform.python_version(),
           params=dict(seconds=a.seconds, warmup=a.warmup, warehouses=1, districts=a.districts, customers=a.customers, items=a.items,
                       prepared=not a.no_prepare, seed=a.seed), drivers={})
for Drv in (Pure, Native):
    d = Drv()
    try:
        out['drivers'][d.name] = run(d)
    except Exception as e:  # noqa: BLE001
        out['drivers'][d.name] = dict(version=d.version, error=(type(e).__name__ + ': ' + ' '.join(str(e).split()))[:300])
        print(f'  {d.name:16} FAILED {out["drivers"][d.name]["error"]}', flush=True)
if a.json:
    json.dump(out, open(a.json, 'w'), indent=1)
