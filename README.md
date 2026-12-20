# Firebird Python driver benchmarks

A weekly speed benchmark, a TPC-C style OLTP workload and a short list of compatibility checks for the two Python drivers of
[Firebird](https://firebirdsql.org/):

- [firebirdsql](https://github.com/nakagami/pyfirebirdsql) — pure Python, speaks the wire protocol itself;
- [firebird-driver](https://github.com/FirebirdSQL/python3-driver) — the official driver, calls the `fbclient` library.

**Results: <https://mariuz.github.io/firebird-python-benchmarks/>**

Both drivers are installed from PyPI at their latest release and run against the official Docker images of
Firebird 3, 4, 5 and the Firebird 6 snapshot. A GitHub Action runs everything every Monday and publishes the page.

- [KNOWN-ISSUES.md](KNOWN-ISSUES.md): what the checks found that needs fixing upstream.
- [ROADMAP.md](ROADMAP.md): what this project should do next.

## Run it yourself

You need Linux on x86-64 (WSL works), Docker, and Python 3.10 or newer with `venv`.

```bash
git clone https://github.com/mariuz/firebird-python-benchmarks
cd firebird-python-benchmarks
./run.sh
```

`run.sh` does the following:

1. makes `.venv` and installs the newest `firebirdsql` and `firebird-driver`;
2. copies the `fbclient` library out of the `firebirdsql/firebird:5` image into `client/` (firebird-driver needs it);
3. for each server: pulls the image, starts it on `127.0.0.1:13060` with `WireCrypt = Enabled`, runs `bench.py`
   (encrypted, then again with `--no-crypt`), `tpcc.py` and `checks.py`, removes the container;
4. writes `docs/data/<date>.json` and rebuilds `docs/index.html`.

A full run takes about 30 minutes. Options are environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `SERVERS` | `3 4 5 6-snapshot` | tags of [`firebirdsql/firebird`](https://hub.docker.com/r/firebirdsql/firebird) to test |
| `PORT` | `13060` | local port the server is published on |
| `CLIENT_TAG` | `5` | image the `fbclient` library is copied from |
| `BENCH_ARGS` | | extra arguments for `bench.py`, for example `--runs 3 --rows 20000` |
| `TPCC_ARGS` | | extra arguments for `tpcc.py`, for example `--seconds 120` |

```bash
SERVERS="5 6-snapshot" BENCH_ARGS="--runs 3" ./run.sh     # a quicker run
```

### Against your own server

Both scripts can be used alone against any server you can reach. The test databases are created in `--dbdir`
on the server and dropped afterwards.

```bash
pip install -r requirements.txt
python bench.py --host 127.0.0.1 --port 3050 --password masterkey --dbdir /tmp --json result.json
python tpcc.py --host 127.0.0.1 --port 3050 --password masterkey --dbdir /tmp --seconds 60
python checks.py 3050 -            # port, fbclient library ("-" for the system one)
```

`checks.py` connects to `127.0.0.1` as `SYSDBA` / `masterkey` and creates its databases in `/var/lib/firebird/data`;
edit the top of the file for anything else.

## What is measured

Each driver is used directly through its DB-API, with one connection and one cursor. Each test runs once to
warm up and then five times; the page shows the median in milliseconds.

| Test | What it does |
|---|---|
| connect and detach | open a connection to an existing database and close it |
| 1,000 round trips | `select 1 from rdb$database`, execute and fetch, a thousand times |
| fetch 100,000 rows | `fetchall()` of five columns: integer, varchar, bigint, double, timestamp |
| insert 5,000 rows | `executemany()` with five parameters, then commit |
| BLOB write, 10 MB | one binary BLOB as a parameter, then commit |
| BLOB read, 10 MB | select it and read it whole |

The rows to fetch are generated on the server, so preparing them costs both drivers the same.

## The OLTP workload

`tpcc.py` follows the design of [TPC-C](https://www.tpc.org/tpcc/): the nine tables (warehouse, district,
customer, history, orders, new_order, order_line, item, stock) and the five transactions with their standard
statement flow and mix.

| Transaction | Share | What it does |
|---|---|---|
| New-Order | 45% | reads warehouse, district and customer, inserts an order with 5 to 15 lines, updates the stock of each; 1% roll back |
| Payment | 43% | updates warehouse, district and customer balances, inserts a history row; 60% find the customer by last name |
| Order-Status | 4% | reads a customer's last order and its lines |
| Delivery | 4% | delivers the oldest new order of every district |
| Stock-Level | 4% | counts recently sold items that are low in stock |

One connection runs the mix for 30 seconds after 5 seconds of warm-up, with no think time and with prepared
statements kept (`--no-prepare` turns that off). Each driver gets its own freshly loaded database and the same
random seed, so both run the same sequence of transactions. The page shows new orders per minute, all
transactions per minute and the median time of each transaction.

**It is not a TPC-C result and must not be compared with one.** The data is one warehouse scaled down
(10 districts, 300 customers each, 10,000 items, where TPC-C has 3,000 and 100,000), there is one terminal
instead of ten per warehouse, no keying or think time, no response-time limits and no audit. Every commit waits
for the disk, so on a slow disk the server sets the pace and the drivers look alike.

## What it does not tell you

- **No network.** Server and drivers share one machine and talk over loopback. Real latency changes the picture,
  most of all for tests with many round trips.
- **Shared runners.** GitHub's virtual machines are noisy. Compare the two columns of one run, not this week's
  milliseconds with last week's.
- **One workload each.** Six small tests are not your application.
- **Defaults only.** Compression is off and nothing is tuned on either side. Wire encryption is on, except in
  the pass that measures what it costs.
- **The Firebird 6 server is a snapshot**, a different build every week, and neither driver states that it supports it.
- **The checks are not a test suite.** They are a list of things that were tried, kept because they found something.

## Files

| File | |
|---|---|
| `bench.py` | the speed benchmark |
| `tpcc.py` | the TPC-C style OLTP workload |
| `checks.py` | the compatibility checks |
| `render.py` | collects a run and writes the page |
| `run.sh` | runs all of it |
| `.github/workflows/benchmark.yml` | the weekly run |
| `docs/` | the published page; `docs/data/` has one JSON file per run |

## Background

The benchmark started as a chapter of the picture book
[Firebird and Python in 2026](https://mariuz.github.io/firebird-python-2026/), which used the benchmark script of
[fbadmin](https://github.com/mariuz/fbadmin). This project measures the drivers directly, without fbadmin's
connection layer, so its numbers differ from the book's.

This is an independent project, not affiliated with the Firebird Project or with the maintainers of either driver.
The scripts and texts were written with AI assistance. MIT licence.
