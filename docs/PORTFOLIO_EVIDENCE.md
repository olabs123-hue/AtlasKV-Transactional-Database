# AtlasKV Engineering Evidence — Bloomberg Portfolio

AtlasKV is a **single-process educational C++17 storage engine**, not a distributed production database. This note distinguishes in-memory commit testing from the separate experimental durable facade.

## Architecture
```mermaid
flowchart TD
  A["CLI / C++ Database API"] --> B["Optimistic transaction begin"]
  B --> C["MVCC point reads at begin version"]
  C --> D{"Commit conflict?"}
  D -->|Yes| E["Reject commit"]
  D -->|No| F["Apply writes under mutex"]
  F --> G["Primary ordered key map"]
  F --> H["Secondary category index"]
  G --> I["Rule-based index-or-scan query"]
  F --> J["Optional explicit snapshot save"]
  K["Separate DurableStore facade"] --> L["CRC32 batch WAL and fsync"]
  L --> M["Replay complete committed frames"]
```

## Code review walkthrough

1. The original `Database` API implements MVCC point-in-time reads and optimistic read/write conflict checks, with a mutex-protected multi-key commit. This mode is **in-memory**, and a regular commit is not durable until an explicit snapshot.
2. The secondary category index narrows category-filtered queries; `explain()` distinguishes index selection from a full scan. The planner is rule-based, not statistical or cost-based.
3. A versioned snapshot saves **current state**, not all MVCC revisions. The loader rejects invalid/truncated inputs. Snapshots are not a general transactional WAL.
4. A separate `DurableStore` facade logs multi-key operations in checksummed, length-delimited frames, synchronizes the log, then applies operations to memory. Recovery replays valid complete frames and truncates incomplete trailing frames. Only writes through this facade are journaled.
5. The engine does not provide serializable transactional range queries, bounded MVCC histories, multi-process WAL writer locking, replication or physical power-loss guarantees.

## Reproducible performance experiment

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target atlaskv_bench --parallel 2
python3 scripts/repeated_benchmark.py --trials 5 --output artifacts/atlaskv_inmemory_benchmark.json
```

The runner invokes the existing `atlaskv_bench` executable in **five fresh processes**, each committing 100,000 distinct single-key values through the **in-memory** `Database` API. It parses elapsed wall time and produces raw per-trial stdout and JSON including CPU model, platform, commit SHA, and observed median/min/max.

CI's `repeatable-benchmark` job attaches the exact JSON; consult its successful run **before citing new throughput values**. Results will vary by shared-runner CPU, contention and compiler, and are not sustained production guarantees or durable commits. The earlier single-machine 437,462 tx/s measurement remains historical, not CI-backed.

## Interview questions

**Why optimistic transactions?** The model permits reads against a begin-version snapshot and checks read/write conflicts before commit, useful for illustrating contention without building a distributed concurrency controller.

**What isolation level is missing?** Transactional range reads and phantom detection are not present; a rule-based `Database::query()` is outside transaction-scoped snapshot semantics.

**What actually survives a crash?** Regular `Database` commits need explicit snapshotting. The experimental single-process `DurableStore` journal has a separate replay path, without a fully proven hardware-durable file creation or power-cut guarantee.

**Why is a median better than one run?** Five fresh-process observations show variation and help avoid anchoring the CV to one noisy sample, although they do not establish steady-state latency distributions.

## CV-safe wording

“Built a C++17 transactional key-value engine with MVCC reads, optimistic multi-key conflict detection, secondary indexing and explicit snapshots; added a separately tested CRC32 WAL facade with restart/torn-tail recovery. Benchmark numbers, if cited, measure synthetic **in-memory single-key commits only**.”

Review [README](../README.md), [C++ CI](../.github/workflows/ci.yml), and the corresponding [Actions runs](https://github.com/olabs123-hue/AtlasKV-Transactional-Database/actions).
