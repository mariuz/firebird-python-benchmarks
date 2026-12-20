# Known issues

What the checks of this project found that needs fixing upstream, and limitations worth knowing.
First seen on 20 December 2026 with firebirdsql 1.5.1, firebird-driver 2.1.2 and the Firebird 6 snapshot
6.0.0.2610. The [results page](https://mariuz.github.io/firebird-python-benchmarks/) shows the current state
every week: when a row there turns to "passed", the entry here is out of date.

Every entry says where it was reported. Pull requests were opened on 20 December 2026; an open pull request is a proposal, not a fix in a release.

| # | Where | Servers | What | Reported |
|---|---|---|---|---|
| 1 | firebirdsql | 4, 5, 6 | INT128 and NUMERIC(38) parameters above 64 bits are stored as wrong values, silently | [PR #155](https://github.com/nakagami/pyfirebirdsql/pull/155), open |
| 2 | firebirdsql | 4, 5 | a `CHARACTER SET OCTETS` value with non-text bytes cannot be read back | [PR #156](https://github.com/nakagami/pyfirebirdsql/pull/156), open |
| 3 | firebirdsql | 6 | binary parameters with non-text bytes are refused: "Malformed string" | [PR #156](https://github.com/nakagami/pyfirebirdsql/pull/156), open |
| 4 | firebirdsql | 6 | text without a character set cannot be read under a UTF8 connection | [PR #142](https://github.com/nakagami/pyfirebirdsql/pull/142), open |
| 5 | firebirdsql | 6 | wire protocol stops at version 17; Firebird 6 has 20 | limitation |
| 6 | firebirdsql | 6 | no CI on Firebird 6 | [PR #154](https://github.com/nakagami/pyfirebirdsql/pull/154), closed |
| 7 | firebird-driver | 6 | its own test suite refuses to run on Firebird 6 | limitation |
| 8 | firebirdsql | 3, 5 | with `wire_crypt=False` the connection fails unless the right authentication plugin is named | not yet |

All snippets assume a connection `con` with `charset='UTF8'` and `cur = con.cursor()`.

## firebirdsql

### 1. Large INT128 and NUMERIC(38) parameters are stored as wrong values

Firebird 4, 5 and 6. The most serious entry here, because nothing fails: the wrong number is stored.

```python
cur.execute("recreate table t (x int128)"); con.commit()
cur.execute("insert into t values (?)", [2**100]); con.commit()
cur.execute("select x from t"); print(cur.fetchone()[0])
# expected 1267650600228229401496703205376, got 0

cur.execute("recreate table t (x numeric(38,6))"); con.commit()
cur.execute("insert into t values (?)", [decimal.Decimal("12345678901234567890.123456")]); con.commit()
cur.execute("select x from t"); print(cur.fetchone()[0])
# expected 12345678901234567890.123456, got -7484280360333.952320
```

Values that fit in 64 bits are stored correctly, which suggests the parameter is sent as a 64-bit integer and
the upper bits are lost. Reading such values is fine; only parameters are affected. firebird-driver stores both
correctly. [fbadmin](https://github.com/mariuz/fbadmin/blob/main/docs/upstream-firebirdsql-fb4-types.md) carries
its own fix and notes on the Firebird 4 types in this driver.

**Proposed fix:** [pull request #155](https://github.com/nakagami/pyfirebirdsql/pull/155) sends such values as INT128
(16 bytes) and anything that fits nowhere as text for the server to convert or refuse.

### 2. OCTETS values with non-text bytes cannot be read back

Firebird 4 and 5.

```python
cur.execute("recreate table t (x varchar(10) character set octets)"); con.commit()
cur.execute("insert into t values (?)", [b"\x00\x01\xff"]); con.commit()
cur.execute("select x from t"); cur.fetchone()
# UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 2
```

The column is binary, but the value is decoded with the connection character set. firebird-driver returns `bytes`.

**Proposed fix:** [pull request #156](https://github.com/nakagami/pyfirebirdsql/pull/156) returns `bytes` for OCTETS columns.

### 3. Firebird 6 refuses binary parameters with non-text bytes

Firebird 6 snapshot only; the same code works on Firebird 4 and 5 for the BLOB.

```python
cur.execute("recreate table t (x blob sub_type binary)"); con.commit()
cur.execute("insert into t values (?)", [b"\x00\x01\xff" * 5000])
# OperationalError: Malformed string
```

The same happens for a `varchar(10) character set octets` parameter. Bytes that happen to be valid text pass.
The cause, found while writing the fix: the driver describes binary data to the server as text in the connection
character set, both a `bytes` parameter sent inline and an OCTETS column when fetching, and Firebird 6 validates
it where older servers did not. Because of this, the speed benchmark here uses ASCII bytes as its BLOB payload.

**Proposed fix:** [pull request #156](https://github.com/nakagami/pyfirebirdsql/pull/156) describes both as
character set OCTETS. Whether the stricter check in Firebird 6 is intended has not been asked of the Firebird
developers.

### 4. Firebird 6: text without a character set cannot be read under a UTF8 connection

```python
cur.execute("recreate table t (v varchar(40) character set none)"); con.commit()
cur.execute("insert into t values ('fifteen chars..')"); con.commit()
cur.execute("select v from t"); cur.fetchone()
# DataError: arithmetic exception, numeric overflow, or string truncation
#            string right truncation  expected length 10, actual 15
```

It fails when the value is longer than a quarter of the declared length. System columns are affected too, for
example `rdb$relation_constraints.rdb$constraint_type`, so tools that read metadata meet it first.
[Pull request #142](https://github.com/nakagami/pyfirebirdsql/pull/142) proposes a fix and is open.

### 5. The wire protocol stops at version 17

A limitation, not a bug. firebirdsql implements the protocol up to version 17. The Firebird source
([`protocol.h`](https://github.com/FirebirdSQL/firebird/blob/master/src/remote/protocol.h)) defines 18
(scrollable cursors over the network), 19 (inline BLOBs) and 20 (flags on prepare, Firebird 6). Client and server
settle on the highest version both know, so the driver talks to Firebird 6 as it does to Firebird 4, and features
that need a newer protocol are out of reach.

### 6. No CI on Firebird 6

The project's CI tests Firebird 2.5, 3, 4 and 5.
[Pull request #154](https://github.com/nakagami/pyfirebirdsql/pull/154), which added the snapshot, was closed;
the maintainer wrote that it will be fixed after Firebird 6 is released.
[Pull request #153](https://github.com/nakagami/pyfirebirdsql/pull/153), which adapts two tests, is open.

### 8. Without wire encryption, no fallback to another authentication plugin

Seen on Firebird 3.0.14 and 5.0.4 with the server set to `WireCrypt = Enabled` and otherwise default.

```python
firebirdsql.connect(host=..., database=..., user="SYSDBA", password="masterkey", wire_crypt=False)
# OperationalError: unavailable database
```

On Firebird 3 (which offers Srp) it works with `auth_plugin_name="Srp"` and fails with the default and with
`"Srp256"`; on Firebird 5 (which offers Srp256) it is the other way round. With `wire_crypt=True` every
combination connects. So the driver appears not to switch to the plugin the server offers when encryption is
off. Not investigated in the code and not reported yet. The benchmark's unencrypted pass works around it by
retrying with `auth_plugin_name="Srp"`.

## firebird-driver

No failing check so far: with the Firebird 5 client library it passed everything on Firebird 4, 5 and the
Firebird 6 snapshot, schemas included.

### 7. Its own test suite does not run on Firebird 6

A limitation. The README says "Requires: Firebird 3+" and says nothing of 6. `tests/conftest.py` picks a test
database by server version (3, 4 or 5) and stops with "Unsupported Firebird version" for anything else, so
nothing in the project is tested against Firebird 6 yet. The driver has no protocol code of its own: what it can
do on Firebird 6 depends on the client library installed, and anything new in the Firebird 6 client API needs a
driver release that knows it.

## Speed, not bugs

These are observations from the benchmark, listed because someone may want to work on them:

- firebird-driver spends most of a large fetch converting values in Python through ctypes; on Firebird 4 and
  newer the pure Python driver fetches rows faster.
- `executemany()` with firebird-driver runs one statement per row; firebirdsql uses the batch API on Firebird 4
  and newer and inserted 5,000 rows about fifteen times faster in the first run here.
- firebirdsql does wire encryption in Python, which is where it loses most on large BLOB reads.
- Small round trips cost firebirdsql two to three times what they cost the native driver.

## Tools met along the way

- fbadmin: `scripts/embedded-test-setup.sh` exits silently on Ubuntu 24.04 (a pipe that ends early under
  `set -o pipefail`). Not reported yet.
