# AtlasKV — C++17 Transactional Key-Value Store and Query Engine

A self-contained educational storage-engine project demonstrating concepts relevant to database engineering: **multi-version reads (MVCC), optimistic transaction validation, secondary indexing, query-plan selection, snapshots, concurrency, and reproducible benchmarks**.

> This is **not** FoundationDB, a distributed database, or a production SQL engine. Standard \`Database\` transactions remain in-memory until a snapshot; a new experimental single-process \`DurableStore\` facade supports fsync-backed write-ahead logging. See [Limitations](#limitations).

**For recruiters:** [Architecture, evidence, benchmarks and interview walkthrough](docs/PORTFOLIO_EVIDENCE.md). The standalone `Database` API is in-memory; the separate `DurableStore` is an experimental WAL facade. These must not be conflated.

## Quick start

Requirements: CMake >= 3.16, C++17 compiler (GCC, Clang or MSVC), and a terminal.

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build --output-on-failure
```

On Linux/macOS, launch `./build/atlaskv_cli` or `./build/atlaskv_bench`. On Windows, use the matching executable under `build/Debug/` or `build/Release/` depending on generator.

## Interactive demo

```text
$ ./build/atlaskv_cli
> PUT order-1 finance 100 shares
OK
> PUT order-2 tech backend service
OK
> GET order-1
finance | 100 shares
> QUERY finance
order-1 | finance | 100 shares
Plan: CATEGORY_INDEX, examined=1, matched=1
> ALL
...
Plan: FULL_SCAN, examined=2, matched=2
> SAVE demo.atkv
SAVED
> EXIT
```

Restore with `./build/atlaskv_cli demo.atkv`. Commands: `PUT key category value`, `GET key`, `DEL key`, `QUERY category`, `ALL`, `SAVE filename`, `EXIT`. Values may contain spaces. CLI limits query results to 1,000.

## API example

```cpp
#include "atlaskv/database.hpp"
using namespace atlaskv;
Database db;
auto tx = db.begin();
tx.put("user:1", {"users", "Alice"});
if (!tx.commit()) { /* retry on optimistic conflict */ }
QueryStats stats;
auto matches = db.query(Query{std::string("users"), std::nullopt, 100}, &stats);
db.save_snapshot("database.atkv");
```

## Architecture

```text
Application / CLI
       |
Transaction API ----------- Read snapshot at begin version
       |                         |
Optimistic commit ---------- Version history (MVCC)
       |
In-memory ordered key map -- Category -> ordered key set
       |                         |
       +---------- Query executor + explain() (index or scan)
       |
Explicit binary snapshot save/load
```

- **MVCC reads:** A transaction reads the latest key revision at or before its begin version, even if another transaction subsequently commits a new value. Versions are retained in memory.
- **Conflict detection:** At commit, the transaction checks read keys and written keys for newer revisions. On conflict, commit returns `false` without applying writes. Multi-key commits are applied together under a mutex.
- **Indexes:** An ordered primary key map and a category-to-key secondary index. Index membership is updated on commit.
- **Query planner:** `explain()` chooses `CategoryIndex` when a category predicate is present, otherwise `FullScan`. `QueryStats` reports records examined and matched. This is rule-based, not cost-based.
- **Snapshots:** `save_snapshot` writes the current records to a versioned binary format through a temporary file and rename. `load_snapshot` validates and replaces database state; it rejects corrupt/truncated input. The snapshot stores **current records only**, not historical MVCC revisions.
- **Concurrency:** Mutex-protected state and tests with four writer threads.

## Experimental durable WAL facade (new)

`DurableStore` in `include/atlaskv/durable_store.hpp` and `src/durable_store.cpp` adds a **single-process**, append-only write-ahead log separate from the original `Database` API. It records a full batch in a length-delimited, CRC32-protected frame, synchronizes the frame before applying it to the in-memory database, and replays complete frames on reopening. An incomplete final record is truncated; corruption in a complete frame is rejected.

```cpp
#include "atlaskv/durable_store.hpp"
atlaskv::DurableStore store("data/atlas.wal"); // directory must already exist
store.put("account:1", {"accounts", "open"});
store.apply({
    {"account:1", atlaskv::Record{"accounts", "updated"}},
    {"account:2", atlaskv::Record{"accounts", "active"}}
});
store.erase("account:2");
```

The [C++ CI run](https://github.com/olabs123-hue/AtlasKV-Transactional-Database/actions/runs/45593773692) covers restart replay, atomic multi-key batches, deletes, torn final records, checksum rejection and Unix process-exit recovery, as well as the existing MVCC/snapshot/concurrency suite. These are functional tests; **no production latency, durability under power loss, or multi-process throughput figures are claimed**.

**Durability boundary:** Only writes made through a single `DurableStore` instance are logged; operations through a separate `Database` instance are not. This facade has no cross-process exclusive file lock, WAL compaction/checkpointing, parent-directory fsync on initial file creation, recovery under disk/media failure, or schema/version migrations. Do not open multiple writers on one WAL. For deployment, the log needs a persistent filesystem (not an ephemeral cloud container).

## Testing and benchmarks

```bash
ctest --test-dir build --output-on-failure
./build/atlaskv_bench
```

Tests cover basic CRUD, read-your-writes, historical reads, conflicts, delete and rollback, indexed filtering, scan filtering, snapshot round-trip, corrupted snapshots, load invalidation, and concurrent writers. CI runs the build and test on Ubuntu.

**Verified repeated GitHub Actions measurement (15 December 2026):** In [successful main-branch CI run 49667862088](https://github.com/olabs123-hue/AtlasKV-Transactional-Database/actions/runs/49667862088), the uploaded `atlaskv-inmemory-repeated` JSON artifact records five independent fresh-process trials of **100,000 sequential single-key in-memory commits each** (500,000 total). Observed throughput was **1,049,211–1,121,632 commits/s**, with a **five-trial median of 1,078,483 commits/s (~1.08M/s)** on a GitHub-hosted Intel Xeon 6975P-C runner. This is **only the original in-memory `Database` benchmark**: it excludes WAL, `fsync`, snapshots, networking, external services, and concurrent commit workloads. It is not durable transaction throughput or a production performance guarantee. The measured numbers and per-trial raw stdout are preserved in the run artifact; see [benchmark procedure](docs/PORTFOLIO_EVIDENCE.md).

**Historical comparison:** A separate single local run on 21 October 2026 measured 100,000 in-memory commits in 0.228591 s (~437,462/s), on a different execution environment. These observations do not establish a causal optimization or comparable hardware conditions.

## Limitations

1. **Original Database transactions are not crash-durable per commit:** They remain in memory until an explicit snapshot. The separate \`DurableStore\` facade adds experimental per-batch WAL sync/replay, but does not make the original API or snapshots a fully crash-safe production storage engine.
2. **Not serializable for range queries:** Transactional point reads and writes are validated, but `Database::query()` is not a transaction-scoped snapshot query and does not protect against range phantoms.
3. **Unbounded MVCC history:** Old revisions are never garbage-collected during a running process; snapshot reload compacts to current state.
4. **No distributed replication, sharding, SQL parser, cost-based planner, B+ tree, or storage pages.**
5. **No cross-process concurrency or file locking.** Snapshot load is designed for controlled use; in-flight transactions are invalidated, but callers must coordinate concurrent API operations and save paths.
6. **Simplified persistence format:** No checksum, encryption, or authentication; do not load untrusted snapshots.

## Suggested roadmap

- **V3:** Experimental WAL facade with checksums, sync ordering, replay and crash-exit tests **implemented**; next add file locking, crash-consistent WAL creation, checkpointing/compaction and stronger fault injection.
- **V4:** Transaction-scoped range reads with phantom detection and safe MVCC garbage collection.
- **V5:** Index statistics and cost-based access-path selection, explain plans, and benchmark comparisons.
- **V6:** Optional disk pages / B+ tree and concurrency profiling.

## Repository layout

```text
include/atlaskv/database.hpp  Public API
src/database.cpp             Storage, transactions, queries, snapshots
include/atlaskv/durable_store.hpp   Experimental durable facade API
src/durable_store.cpp        Checksummed sync-backed WAL/replay
tests/test_durable_store.cpp  WAL recovery and corruption tests
src/main.cpp                 Interactive CLI
benchmarks/bench.cpp         Reproducible local benchmark
 tests/test_database.cpp     Automated regression tests
.github/workflows/ci.yml    CI pipeline
CMakeLists.txt               Cross-platform build
ARCHITECTURE.md              Design decisions
LICENSE                      MIT license
```

## Technical summary

**AtlasKV — Transactional Key-Value Store & Query Engine | C++17, CMake, GitHub Actions:** Implemented historical MVCC reads, optimistic multi-key transactions with conflict detection, secondary category indexes, query-plan selection, binary snapshot recovery, and automated concurrency tests; benchmarked 100,000 in-memory commits locally (machine-specific throughput).
