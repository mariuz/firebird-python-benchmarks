#!/usr/bin/env python3
"""Collects one run into docs/data/<date>.json and writes docs/index.html from all the runs kept there.

    python render.py --collect work     after run.sh has filled work/
    python render.py                    only rebuild the page
"""
import argparse, datetime, glob, html, json, os, re

REPO = 'https://github.com/mariuz/firebird-python-benchmarks'
TESTS = [('connect', 'connect and detach'), ('roundtrips', '{roundtrips:,} round trips'), ('fetch', 'fetch {rows:,} rows'),
         ('insert', 'insert {inserts:,} rows'), ('blob_write', 'BLOB write, {blob_mb} MB'), ('blob_read', 'BLOB read, {blob_mb} MB')]
PURE, NATIVE = 'firebirdsql', 'firebird-driver'
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'docs', 'data')
e = html.escape

p = argparse.ArgumentParser()
p.add_argument('--collect', default=None)
p.add_argument('--client-tag', default='5')
p.add_argument('--date', default=None)
a = p.parse_args()


def order(tag):
    return [int(x) for x in re.findall(r'\d+', tag)] or [99]


if a.collect:
    run = dict(date=a.date or datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d'), client_tag=a.client_tag, servers={})
    for f in sorted(glob.glob(os.path.join(a.collect, 'bench-*.json'))):
        tag = os.path.basename(f)[6:-5]
        run['servers'][tag] = dict(bench=json.load(open(f)))
        pl = os.path.join(a.collect, f'plain-{tag}.json')
        if os.path.exists(pl):
            run['servers'][tag]['bench_plain'] = json.load(open(pl))
        t = os.path.join(a.collect, f'tpcc-{tag}.json')
        if os.path.exists(t):
            run['servers'][tag]['tpcc'] = json.load(open(t))
        c = os.path.join(a.collect, f'checks-{tag}.json')
        if os.path.exists(c):
            run['servers'][tag]['checks'] = json.load(open(c))
    if not run['servers']:
        raise SystemExit('nothing to collect in ' + a.collect)
    os.makedirs(DATA, exist_ok=True)
    json.dump(run, open(os.path.join(DATA, run['date'] + '.json'), 'w'), indent=1)

runs = [json.load(open(f)) for f in sorted(glob.glob(os.path.join(DATA, '2*.json')))]
if not runs:
    raise SystemExit('no runs in docs/data')
json.dump([r['date'] for r in runs], open(os.path.join(DATA, 'index.json'), 'w'))
last = runs[-1]
tags = sorted(last['servers'], key=order)


def ms(v):
    return f'{v:,.1f}' if v < 100 else f'{v:,.0f}'


def med(bench, drv, test):
    t = bench['drivers'].get(drv, {}).get('tests', {}).get(test, {})
    return t.get('median'), t.get('error')


def ratio(bench, test):
    x, y = med(bench, PURE, test)[0], med(bench, NATIVE, test)[0]
    return x / y if x and y else None


def verdict(r):
    if r is None:
        return '', ''
    if 0.9 <= r <= 1.1:
        return 'even', 'even'
    return (f'native, {r:.1f}×', 'nat') if r > 1 else (f'firebirdsql, {1 / r:.1f}×', 'pure')


def label(bench, key, text):
    return text.format(**bench['params'])


def server_name(tag, bench):
    info = bench['drivers'].get(NATIVE, {}).get('info', {})
    sv = info.get('server_version') or ''
    m = re.search(r'\d+\.\d+\.\d+\.(\d+)', sv)   # "LI-V6.3.4.1812 Firebird 5.0": only the last number is the build
    eng = info.get('engine') or tag
    return 'Firebird ' + eng + ('.' + m.group(1) if m and info.get('engine') else '') + (' (snapshot)' if 'snapshot' in tag else '')


def short(tag):
    return 'FB ' + tag.replace('-snapshot', ' snapshot')


def chart(title, sub, rows, unit, fmt=ms):
    """Small grouped horizontal bar chart: one row per server, one bar per driver. rows: (label, firebirdsql, native)."""
    top = max([v for _, x, y in rows for v in (x, y) if v] or [1])
    L, BW, RH = 92, 150, 40
    h = len(rows) * RH + 6
    g = [f'<line class="ax" x1="{L}" y1="0" x2="{L}" y2="{h - 4}"/>']
    for i, (lab, x, y) in enumerate(rows):
        y0 = i * RH + 5
        g.append(f'<g class="row"><text class="lab" x="{L - 8}" y="{y0 + 17}" text-anchor="end">{e(lab)}</text>')
        for j, (v, cls, name) in enumerate(((x, 'b1', PURE), (y, 'b2', NATIVE))):
            yy = y0 + j * 14
            if v:
                bw = max(4, v / top * BW)
                g.append(f'<path class="{cls}" d="M{L} {yy}h{bw - 4:.1f}a4 4 0 0 1 4 4v4a4 4 0 0 1 -4 4h-{bw - 4:.1f}z"><title>{e(lab)}, {name}: {fmt(v)} {e(unit)}</title></path>'
                         f'<text x="{L + bw + 6:.1f}" y="{yy + 10}">{fmt(v)}</text>')
            else:
                g.append(f'<text class="lab" x="{L + 6}" y="{yy + 10}">failed</text>')
        g.append('</g>')
    return (f'<figure><figcaption>{e(title)}<span>{e(sub)}</span></figcaption>'
            f'<svg viewBox="0 0 320 {h}" role="img" aria-label="{e(title)}: {e(sub)}, by server and driver">{"".join(g)}</svg></figure>')


ISSUES = REPO + '/blob/main/KNOWN-ISSUES.md'
# failing checks of firebirdsql that have an entry in KNOWN-ISSUES.md: check name -> (entry number, anchor)
KNOWN = {
    'INT128 parameter, 2**100': (1, '#1-large-int128-and-numeric38-parameters-are-stored-as-wrong-values'),
    'NUMERIC(38,6) parameter': (1, '#1-large-int128-and-numeric38-parameters-are-stored-as-wrong-values'),
    'VARCHAR OCTETS parameter, any bytes': (2, '#2-octets-values-with-non-text-bytes-cannot-be-read-back'),
    'binary BLOB parameter, any bytes': (3, '#3-firebird-6-refuses-binary-parameters-with-non-text-bytes'),
    'read VARCHAR CHARACTER SET NONE, UTF8 connection': (4, '#4-firebird-6-text-without-a-character-set-cannot-be-read-under-a-utf8-connection'),
    'read RDB$CONSTRAINT_TYPE': (4, '#4-firebird-6-text-without-a-character-set-cannot-be-read-under-a-utf8-connection'),
}


def check_states(run):
    return {(t, c['driver'], c['check']): c['status'] for t, s in run['servers'].items() for c in s.get('checks', []) if c['status'] != 'INFO'}


LEGEND = f'<p class="legend"><span><i style="background:var(--s1)"></i>{PURE}</span><span><i style="background:var(--s2)"></i>{NATIVE}</span></p>'

out = []
w = out.append
b0 = last['servers'][tags[0]]['bench']
ver = {d: next((last['servers'][t]['bench']['drivers'][d]['version'] for t in tags if d in last['servers'][t]['bench']['drivers']), '?') for d in (PURE, NATIVE)}

w(f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Firebird Python driver benchmarks</title>
<meta name="description" content="Weekly speed benchmark and compatibility checks of the two Python drivers for Firebird: firebirdsql and firebird-driver.">
<style>
:root {{ --bg:#fbfaf7; --fg:#22201c; --mut:#6b665c; --line:#ddd8cc; --head:#f1ede3; --nat:#1f5f8b; --pure:#1d7a6c; --bad:#a8322a; --ok:#2f7a3d; --card:#ffffff; --s1:#257de0; --s2:#f47230; --grid:#e7e7e7; --axis:#c2c2c2; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#17181a; --fg:#e8e6e1; --mut:#a09b90; --line:#34363a; --head:#202226; --nat:#7fb8e0; --pure:#6fcdbb; --bad:#f08a80; --ok:#7fcf8e; --card:#191919; --s1:#338ced; --s2:#e76624; --grid:#303030; --axis:#474747; }} }}
* {{ box-sizing:border-box }} body {{ margin:0; background:var(--bg); color:var(--fg); font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif }}
main {{ max-width:980px; margin:0 auto; padding:28px 18px 60px }} h1 {{ font-size:1.9rem; margin:0 0 6px; text-wrap:balance }} h2 {{ font-size:1.3rem; margin:40px 0 8px }} h3 {{ font-size:1.05rem; margin:26px 0 6px }}
p {{ margin:8px 0 }} .mut {{ color:var(--mut) }} a {{ color:var(--nat) }} code {{ font-family:ui-monospace,Consolas,monospace; font-size:.92em }}
.scroll {{ overflow-x:auto }} table {{ border-collapse:collapse; width:100%; margin:8px 0 4px; font-variant-numeric:tabular-nums }}
th,td {{ padding:7px 10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top }} th {{ background:var(--head); font-weight:600; font-size:.9rem }}
td.n,th.n {{ text-align:right; white-space:nowrap }} td.nat::before, td.pure::before {{ content:''; display:inline-block; width:10px; height:10px; border-radius:3px; margin-right:7px; background:var(--s2) }} td.pure::before {{ background:var(--s1) }} td.n.nat::before, td.n.pure::before {{ display:none }} .even {{ color:var(--mut) }} td.nw {{ white-space:nowrap }}
.pass {{ color:var(--ok) }} .fail {{ color:var(--bad); font-weight:600 }} .msg {{ display:block; color:var(--mut); font-weight:400; font-size:.82rem; max-width:34ch }}
nav a {{ margin-right:16px }}
.charts {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(290px,1fr)); gap:14px; margin:12px 0 }}
figure {{ margin:0; background:var(--card); border:1px solid var(--line); border-radius:8px; padding:12px 12px 6px }} figcaption {{ font-weight:600; font-size:.95rem }} figcaption span {{ display:block; font-weight:400; font-size:.8rem; color:var(--mut) }}
svg {{ display:block; width:100%; height:auto; font:12px system-ui,-apple-system,"Segoe UI",Roboto,sans-serif }} svg text {{ fill:var(--fg) }} svg .lab {{ fill:var(--mut) }} svg .b1 {{ fill:var(--s1) }} svg .b2 {{ fill:var(--s2) }} svg .ax {{ stroke:var(--axis) }} svg g.row:hover path {{ opacity:.8 }}
.legend {{ display:flex; gap:18px; font-size:.9rem; margin:10px 0 0 }} .legend i {{ display:inline-block; width:12px; height:12px; border-radius:3px; margin-right:6px; vertical-align:-1px }} footer {{ margin-top:48px; color:var(--mut); font-size:.9rem }}
</style></head><body><main>
<h1>Firebird Python driver benchmarks</h1>
<p class="mut">firebirdsql {e(ver[PURE])} (pure Python) against firebird-driver {e(ver[NATIVE])} (official, through fbclient). Last run: {e(last['date'])}. Runs every week.</p>
<nav><a href="{REPO}#readme">How to run it</a><a href="{REPO}/blob/main/KNOWN-ISSUES.md">Known issues</a><a href="{REPO}/blob/main/ROADMAP.md">Roadmap</a><a href="data/{e(last['date'])}.json">Raw data of this run</a></nav>

<h2>Speed</h2>
<p>Median time in milliseconds of {b0['params']['runs']} runs after {b0['params']['warmup']} warm-up, each driver used directly through its DB-API. The last column says which driver was faster and by how much; within 10% is called even.</p>
''')
w(LEGEND + '<div class="charts">')
for key, text in TESTS:
    w(chart(label(b0, key, text), 'milliseconds, shorter is faster', [(short(t), med(last['servers'][t]['bench'], PURE, key)[0], med(last['servers'][t]['bench'], NATIVE, key)[0]) for t in tags], 'ms'))
w('</div><p class="mut">Each chart has its own scale. The numbers behind the charts are in the tables below.</p>')
for tag in tags:
    b = last['servers'][tag]['bench']
    crypt = b['drivers'].get(NATIVE, {}).get('info', {}).get('wire_crypt')
    w(f'<h3>{e(server_name(tag, b))}</h3><div class="scroll"><table><tr><th>Test</th><th class="n">firebirdsql</th><th class="n">firebird-driver</th><th>Faster</th></tr>')
    for key, text in TESTS:
        cells = []
        for d in (PURE, NATIVE):
            v, err = med(b, d, key)
            cells.append(f'<td class="n">{ms(v)}</td>' if v else f'<td class="n fail">failed<span class="msg">{e(err or "not run")}</span></td>')
        t, cls = verdict(ratio(b, key))
        w(f'<tr><td>{e(label(b, key, text))}</td>{cells[0]}{cells[1]}<td class="{cls}">{e(t)}</td></tr>')
    w(f'</table></div><p class="mut">Image <code>firebirdsql/firebird:{e(tag)}</code>; wire encryption: {e(crypt or "default")}.</p>')

ptags = [t for t in tags if last['servers'][t].get('bench_plain')]
if ptags:
    w('<h2>What wire encryption costs</h2><p>The same tests with wire encryption switched off by the client (the servers run with <code>WireCrypt = Enabled</code>). firebirdsql encrypts in Python, fbclient in C, so the gap between the two columns of a driver is the price of encryption in that driver. Median of 3 runs, milliseconds.</p>')
    w('<div class="scroll"><table><tr><th rowspan="2">Server</th><th rowspan="2">Test</th><th colspan="3">firebirdsql</th><th colspan="3">firebird-driver</th></tr><tr>' + '<th class="n">encrypted</th><th class="n">plain</th><th class="n">encrypted ÷ plain</th>' * 2 + '</tr>')
    for t in ptags:
        be, bp = last['servers'][t]['bench'], last['servers'][t]['bench_plain']
        for key, text in TESTS[1:]:
            row = f'<tr><td class="nw">{e(short(t))}</td><td>{e(label(be, key, text))}</td>'
            for d in (PURE, NATIVE):
                x, y = med(be, d, key)[0], med(bp, d, key)[0]
                row += (f'<td class="n">{ms(x)}</td>' if x else '<td class="n fail">failed</td>') + (f'<td class="n">{ms(y)}</td>' if y else '<td class="n fail">failed</td>') + (f'<td class="n">{x / y:.2f}</td>' if x and y else '<td></td>')
            w(row + '</tr>')
    w('</table></div>')

TX = [('new_order', 'New-Order'), ('payment', 'Payment'), ('order_status', 'Order-Status'), ('delivery', 'Delivery'), ('stock_level', 'Stock-Level')]
ttags = [t for t in tags if last['servers'][t].get('tpcc')]
if ttags:
    tp0 = last['servers'][ttags[0]]['tpcc']['params']

    def tp(t, d, k):
        return last['servers'][t]['tpcc']['drivers'].get(d, {}).get(k)
    w(f'''<h2>OLTP: a TPC-C style workload</h2>
<p>The nine tables and five transactions of TPC-C (New-Order 45%, Payment 43%, Order-Status, Delivery and Stock-Level 4% each), run for {tp0['seconds']:g} seconds by one connection without think time, with prepared statements kept. Both drivers get the same data and the same sequence of transactions. <strong>This is not a TPC-C result</strong> and cannot be compared with one: one warehouse scaled down ({tp0['districts']} districts, {tp0['customers']:,} customers each, {tp0['items']:,} items), one terminal, nothing audited.</p>''')
    w(LEGEND + '<div class="charts">')
    w(chart('New orders per minute', 'higher is better', [(short(t), tp(t, PURE, 'new_orders_per_minute'), tp(t, NATIVE, 'new_orders_per_minute')) for t in ttags], 'per minute', lambda v: f'{v:,.0f}'))
    w(chart('All transactions per minute', 'higher is better', [(short(t), tp(t, PURE, 'tpm'), tp(t, NATIVE, 'tpm')) for t in ttags], 'per minute', lambda v: f'{v:,.0f}'))
    for k, name in TX[:2]:
        w(chart(f'{name}: median time', 'milliseconds, shorter is faster', [(short(t), (tp(t, PURE, 'tx') or {}).get(k, {}).get('median'), (tp(t, NATIVE, 'tx') or {}).get(k, {}).get('median')) for t in ttags], 'ms'))
    w('</div>')
    w('<div class="scroll"><table><tr><th>Server</th><th>Driver</th><th class="n">New orders/min</th><th class="n">Transactions/min</th>' + ''.join(f'<th class="n">{n}, ms</th>' for _, n in TX) + '</tr>')
    for t in ttags:
        for d in (PURE, NATIVE):
            r = last['servers'][t]['tpcc']['drivers'].get(d, {})
            if 'error' in r or not r:
                w(f'<tr><td class="nw">{e(server_name(t, last["servers"][t]["bench"]))}</td><td class="nw">{d}</td><td class="fail" colspan="{2 + len(TX)}">failed<span class="msg">{e(r.get("error", "not run"))}</span></td></tr>'); continue
            w(f'<tr><td class="nw">{e(server_name(t, last["servers"][t]["bench"]))}</td><td class="nw">{d}</td><td class="n">{r["new_orders_per_minute"]:,}</td><td class="n">{r["tpm"]:,}</td>'
              + ''.join(f'<td class="n">{ms(r["tx"][k]["median"]) if k in r["tx"] else "–"}</td>' for k, _ in TX) + '</tr>')
    w('</table></div><p class="mut">Times are the median of each transaction, commit included. Every commit waits for the disk (forced writes are on), so on a slow disk the server, not the driver, sets the pace.</p>')

w('<h2>Compatibility checks</h2><p>The same short list of things tried with each driver on each server. It is not a test suite; a failed cell shows what the driver or the server answered. What is behind the failures is in the <a href="' + REPO + '/blob/main/KNOWN-ISSUES.md">known issues</a>.</p>')
ctags = [t for t in tags if last['servers'][t].get('checks')]
prev = next((r for r in reversed(runs[:-1]) if any(s.get('checks') for s in r['servers'].values())), None)
if prev and ctags:
    now, was = check_states(last), check_states(prev)
    diff = [(k, was[k], now[k]) for k in now if k in was and was[k] != now[k]]
    new = [k for k in now if k not in was and now[k] == 'FAIL' and k[0] in prev['servers']]
    if diff or new:
        w(f'<h3>Changed since {e(prev["date"])}</h3><ul>')
        for (t, d, n), a0, b1 in diff:
            w(f'<li><strong class="{"pass" if b1 == "PASS" else "fail"}">{"now passes" if b1 == "PASS" else "now fails"}</strong>: {e(n)} ({d}, {e(short(t))})</li>')
        for t, d, n in new:
            w(f'<li><strong class="fail">new check, fails</strong>: {e(n)} ({d}, {e(short(t))})</li>')
        w('</ul>')
    else:
        w(f'<p class="mut">No check changed since the run of {e(prev["date"])}.</p>')
if ctags:
    names = []
    for t in ctags:
        for c in last['servers'][t]['checks']:
            if c['status'] != 'INFO' and c['check'] not in names:
                names.append(c['check'])
    w('<div class="scroll"><table><tr><th rowspan="2">Check</th>' + ''.join(f'<th colspan="2">{e(server_name(t, last["servers"][t]["bench"]))}</th>' for t in ctags) + '</tr><tr>' + '<th>firebirdsql</th><th>firebird-driver</th>' * len(ctags) + '</tr>')
    tot = {}
    for n in names:
        row = f'<tr><td>{e(n)}</td>'
        for t in ctags:
            for d in (PURE, NATIVE):
                c = next((c for c in last['servers'][t]['checks'] if c['check'] == n and c['driver'] == d), None)
                if not c:
                    row += '<td class="mut">not run</td>'
                elif c['status'] == 'PASS':
                    row += '<td class="pass">passed</td>'; tot[(t, d)] = tot.get((t, d), 0) + 1
                else:
                    k = KNOWN.get(n) if d == PURE else None
                    note = f' <a href="{ISSUES}{k[1]}">known issue {k[0]}</a>' if k else (' <strong>not in the known issues</strong>' if 'Firebird 6 schemas' not in n else '')
                    row += f'<td class="fail">failed{note}<span class="msg">{e(c["message"])}</span></td>'
        w(row + '</tr>')
    w('<tr><th>Passed</th>' + ''.join(f'<th>{tot.get((t, d), 0)} of {len(names)}</th>' for t in ctags for d in (PURE, NATIVE)) + '</tr></table></div>')
    w('<p class="mut">The schema check uses Firebird 6 syntax, so it fails on older servers for both drivers.</p>')

w('<h2>History</h2><p>Time of firebirdsql divided by time of firebird-driver, run by run. Above 1 the native driver was faster, below 1 the pure Python one. The runs are on shared virtual machines, so small changes from week to week mean nothing.</p>')
for tag in tags:
    rows = [r for r in runs if tag in r['servers']][-26:]
    b = last['servers'][tag]['bench']
    w(f'<h3>{e(server_name(tag, b))}</h3><div class="scroll"><table><tr><th>Run</th><th>Server</th><th>firebirdsql</th><th>firebird-driver</th>' + ''.join(f'<th class="n">{e(label(b, k, t))}</th>' for k, t in TESTS) + '</tr>')
    for r in reversed(rows):
        rb = r['servers'][tag]['bench']
        w(f'<tr><td><a href="data/{e(r["date"])}.json">{e(r["date"])}</a></td><td>{e(server_name(tag, rb).replace("Firebird ", "").replace(" (snapshot)", ""))}</td>' + ''.join(f'<td>{e(rb["drivers"].get(d, {}).get("version", "?"))}</td>' for d in (PURE, NATIVE))
          + ''.join((lambda x: f'<td class="n {verdict(x)[1]}">{x:.2f}</td>' if x else '<td class="n fail">failed</td>')(ratio(rb, k)) for k, _ in TESTS) + '</tr>')
    w('</table></div>')

w(f'''<h2>How to read this</h2>
<p>Each run uses one machine: the server in Docker and both drivers beside it, connected over loopback with the server's default settings (wire encryption on from Firebird 3, compression off). There is no network latency, which favours whichever driver needs more round trips. Last run on {e(b0['platform'])}, Python {e(b0['python'])}, {b0['cpus']} CPUs; firebird-driver used the client library of the <code>firebirdsql/firebird:{e(last.get('client_tag', '5'))}</code> image.</p>
<p>Row fetching and inserts spend most of their time in Python for both drivers. BLOB payloads are ASCII bytes, because firebirdsql cannot send arbitrary bytes to a Firebird 6 server at the moment. The Firebird 6 server is a snapshot build that changes from week to week.</p>
<footer>An independent project, not affiliated with the Firebird Project or the maintainers of either driver. Scripts and this page were written with AI assistance. <a href="{REPO}">Source on GitHub</a>, MIT licence.</footer>
</main></body></html>
''')
open(os.path.join(HERE, 'docs', 'index.html'), 'w', encoding='utf-8').write(''.join(out))
print('docs/index.html:', len(runs), 'run(s), last', last['date'])
