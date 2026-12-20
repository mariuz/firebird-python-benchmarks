# Roadmap

What this project should do next, roughly in order. Nothing here is promised.

## Soon

- [x] Report the bugs in [KNOWN-ISSUES.md](KNOWN-ISSUES.md) to the projects they belong to: pyfirebirdsql pull
      requests #155 (128-bit parameters) and #156 (binary data), beside #142.
- [ ] Follow those pull requests to a release, then drop the workarounds here (the ASCII BLOB payload).
- [ ] Report the fbadmin script problem listed under "Tools met along the way".
- [x] Mark a check on the page as "known" when it has an entry in KNOWN-ISSUES.md, and flag a check that
      changes from one week to the next (a new failure, or a fix that arrived).
- [x] Run each server with wire encryption off as well, to show what encryption in Python costs firebirdsql.
- [x] Record the exact build of the Firebird 6 snapshot in the history table.

## Benchmark

- [ ] A run with network latency (for example `tc netem` with 1 ms and 20 ms), because loopback hides the cost
      of round trips.
- [ ] Wire compression on, where both sides support it.
- [ ] More tests: prepared statement reuse, a wide table with 50 columns, `fetchmany`, stored procedure calls,
      a backup through the services API, events.
- [ ] The Firebird 4 types on their own: DECFLOAT, INT128, time zones.
- [ ] Larger sizes: a million rows, a 100 MB BLOB.
- [ ] firebird-driver with each client library (3, 4, 5, 6), not only the Firebird 5 one.
- [ ] Python versions: 3.10 to 3.14, and the free-threaded build.
- [ ] Development versions of both drivers from Git beside the PyPI releases, to see a change before it ships.
- [ ] Other drivers that appear, and the SQLAlchemy dialect on top of each driver.

## OLTP

- [x] A TPC-C style workload with one connection.
- [ ] Several terminals at once (threads or processes), to see how each driver behaves under concurrency.
- [ ] More warehouses and the full TPC-C sizes, with longer runs.
- [ ] The same workload with forced writes off, to take the disk out of the comparison.
- [ ] A read-mostly workload in the style of TPC-H or pgbench's select-only mode.

## Checks

- [ ] Checks for what Firebird 6 adds beyond schemas, as the release takes shape.
- [ ] Scrollable cursors and inline BLOBs, which need wire protocol 18 and 19.
- [ ] Character sets other than UTF8: WIN1252, NONE as the connection character set.
- [ ] Run the two drivers' own test suites against the snapshot and publish the result.

## Page

- [x] Bar charts of the last run.
- [ ] A chart of the ratios over time, once there are enough runs to draw one.
- [ ] An RSS or Atom feed of changes in the checks.

## Not planned

- Tuning either driver or the server to win a test.
- A single score. The two drivers are fast at different things.
