# MiniChalk

MiniChalk is an independent educational feature computation engine: define async Python features, request outputs, and inspect the dependency graph and actual execution timings. Its fraud detection demo connects SQLite data to a FastAPI engine and a compact Next.js developer console. It is inspired by public feature-platform concepts and is not affiliated with Chalk.

## Latest experiment: selective Python fallback

Inspired by Chalk's symbolic interpreter, MiniChalk can partition a synthetic feature batch so only rows needing a Python-only branch are sent through Python. In this live console run, 99,000 of 100,000 rows ran natively: **45.1 ms → 2.8 ms (16.0×)**, with zero output difference. The recorded seven-run benchmark below measured 9.1× at the same fallback rate; timings vary by run and hardware. These are MiniChalk results, not measurements of Chalk.

![Live selective fallback benchmark in MiniChalk](docs/screenshots/selective-fallback.png)

[Experiment details and reproducible benchmark](#beyond-whole-resolver-fallback-partition-by-control-flow) · [Original feature computation console](docs/screenshots/overview-populated.png)

## Quick start

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/getting-started/installation/), Node 22+, and npm. Install dependencies with Node 22+ so npm includes the required native packages. The frontend also pins a project-local Node 22 runtime for scripts.

From this directory:

```sh
make install
make dev
```

Open **http://localhost:3000**. OpenAPI/Swagger is at **http://localhost:8000/docs**. Ctrl-C stops both services. The first backend startup creates and seeds `backend/data/minichalk.sqlite3`; the console initially shows honest empty states.

Or use two terminals:

```sh
cd backend
uv sync --frozen
uv run uvicorn app.main:app --reload --port 8000
```

```sh
cd frontend
npm ci
npm run dev
```

For a production build of the local console: `cd frontend && npm run build && npm start`. Keep the backend running. `BACKEND_URL` configures the Next.js API proxy (default `http://127.0.0.1:8000`). `MINICHALK_DB` configures the backend SQLite path. This demo is intended for local use and has no authentication.

## Architecture

```mermaid
flowchart LR
    UI[Next.js console\nTanStack Query / React Flow] -->|same-origin API proxy| API[FastAPI / Pydantic]
    API --> R[Executable feature registry]
    R --> P[Deterministic minimal DAG planner]
    P --> E[TaskGroup DAG executor\nglobal bounded concurrency]
    E <--> C[TTL cache\nper-key single-flight locks]
    E --> S[Async source adapters]
    S --> DB[(SQLite / aiosqlite)]
    E --> T[Monotonic execution spans]
    T --> DB
    DB -->|persisted traces / observed stats| API
```

`backend/app/engine/` contains graph validation, cache, executor, and trace models. `features/fraud.py` defines the nine real executable features. `sources/` owns data access; API handlers delegate computation to the engine. `frontend/` provides Overview, Feature Explorer, Query Playground, and Trace Explorer. API types are generated from the actual OpenAPI schema, not maintained separately.

### Registry and planning

Decorators register async functions with explicit dependencies, return type validation, TTLs, descriptions, and an explicit definition version. Registration rejects duplicates and sync functions. Startup validates all definitions; each query resolves only the transitive closure of its requested outputs. Sorted traversal produces stable node ordering, layers, and directed edges; missing definitions and cycles produce useful errors. A shared dependency appears once, including in diamond graphs and multi-output queries.

```python
from app.engine.registry import Registry

registry = Registry()

@registry.feature("user.base", ttl_seconds=30, version="1")
async def base(ctx) -> int:
    return 4

@registry.feature("user.double", dependencies=["user.base"], version="1")
async def double(ctx, deps) -> int:
    return deps["user.base"] * 2
```

Add demo definitions to `build_registry()` to expose them through the API. Functions execute as Python; the frontend cannot submit code. Return annotations are validated strictly with Pydantic and converted to JSON before caching. Query parameters must be a JSON object. Demo formulas deliberately do not change with parameters, but keys still distinguish parameters.

### Async scheduling and failures

One TaskGroup task is created per plan node. It awaits its prerequisites, then a per-key cache lock, then the process-wide compute semaphore. Dependency waits consume no compute permits, preventing a low-concurrency dependency deadlock. Ready branches run as soon as their dependencies complete; execution is not gated by topological layers.

A failing task cancels siblings, and TaskGroup drains all tasks before the query completes. No dependent function executes after a prerequisite fails, and no partial query result is returned. Completed, successful feature values may remain cached if another branch later fails; failures and incomplete feature computations are never cached. A timeout returns a trace with `status: timeout`; caller cancellation is re-raised after trace persistence. Query execution failures are represented in the returned trace (HTTP 200), while invalid requests use 422 and unknown entities/resources use 404.

The deadline covers planning-independent execution and cache waits; trace persistence happens afterward and is excluded from the execution duration. asyncio cancellation is cooperative: uncooperative CPU-bound user code cannot be forcibly interrupted. SQLite operations use aiosqlite's worker thread, never blocking calls on the event loop.

### Caching and freshness

The bounded, process-local cache has 4,096 entries, TTL expiration, LRU eviction, isolated copied values, and entity/feature invalidation. Keys contain feature identity, entity identity, canonical JSON parameters, and a hash of the feature's version plus all transitive dependency versions. **Increment the explicit version when changing a definition.** Bypass neither reads nor populates the cache.

Per-key locks coalesce concurrent successful cache misses. Waiters reuse a completed result, or compute after the producer fails/cancels; there is no detached producer task. TTL-zero features and cache-bypassed requests deliberately do not coalesce. Locks are reference-counted and removed when no requests use them.

Invalidating a feature invalidates it and every transitive dependent. Entity invalidation covers that entity's complete cache. A generation fence prevents computations started before invalidation from writing late results back into the cache. The fence is deliberately conservative and global: unrelated in-flight writes can also be discarded.

TTL caching is **not** a source snapshot or freshness guarantee. A derived value may remain cached after a dependency expires or changes; reading new dependencies does not automatically invalidate that value. Source mutations must call coherent entity/feature invalidation; the demo has no data mutation API. The executor conservatively visits the complete static plan even when a downstream output is cached, keeping the displayed graph and executed plan aligned. It does not prune dependency tasks based on a downstream cache hit.

### Data and risk formula

Three seeded users have normal, elevated, and suspicious histories across users, transactions, merchants, devices, and device_sessions. Randomness uses seed 42. The initial UTC reference time is persisted with the dataset; windowed features use that time rather than the moving wall clock. This prevents the ten-minute demo window silently emptying during a presentation. Use a new database path to seed a fresh dataset.

`fraud_score` is a transparent, deterministic **demonstration score**, not a trained model:

```text
velocity = min(20, count_10m / max(1, count_24h / 144))
device_risk = min(1, max_observed_device_risk + max(0, unique_devices - 2) * .04)
score = 100 * (
    .30 * min(1, velocity / 10)
  + .25 * device_risk
  + .20 * max_recent_merchant_risk
  + .15 * min(1, spend_24h / 20000)
  + .10 * min(1, average_transaction_amount / 1000)
)
```

Device and merchant adapters each include an explicitly artificial 120ms async I/O delay, with no remote call. Their independent intervals visibly overlap in a cold-cache trace.

### Symbolic resolver experiment: scalar Python to native batches

Inspired by Nathan Fenner's [Symbolic Python Interpreter](https://chalk.ai/blog/symbolic-python-interpreter) engineering post, the batch experiment uses the **same** pure fraud-scoring formula as the original online resolver. The ordinary single-entity DAG still evaluates Python resolvers; this is a separate columnar compute path, not a claim that the entire service is accelerated.

```mermaid
flowchart LR
    F["Trusted Python function"] --> AST["Parse AST"]
    AST --> IR["Lower numeric expressions"]
    IR --> C["NumPy column kernels"]
    C --> O["Batch of scores"]
    AST -->|unsupported syntax| P["Scalar Python fallback"]
    C -->|unsafe numeric evaluation| P
    P --> O
```

Given ordinary scalar code, e.g.:

```python
def discounted_price(price: float, discount: float) -> float:
    return max(0.0, price - discount)
```

the compiler constructs the expression `maximum(0.0, subtract(price, discount))` once, then evaluates it over contiguous float64 columns. NumPy's numeric operations execute in native code rather than calling Python once per row. Many NumPy numeric kernels release the GIL, but the Python tree dispatcher still acquires it; this does not promise multicore execution or implement Velox/SIMD explicitly.

Try the **Symbolic execution** console page, or the FastAPI `POST /api/symbolic/benchmark` endpoint. The page runs a fresh comparison on the server, not a canned animation. The benchmark CLI is also reproducible:

```sh
cd backend
uv run python ../benchmarks/symbolic.py --rows 1 1000 100000 --repeats 7
```

An example measured run is recorded in [benchmarks/symbolic_results.json](benchmarks/symbolic_results.json).
In that run, the 100,000-row workload took roughly **119.0 ms in scalar Python vs 1.95 ms with NumPy (61.1×)**; the NumPy path was slower for a single row. Both compared outputs matched for the generated test data. Compilation is reported separately, and the measurements exclude SQLite, HTTP, feature retrieval, and input generation. They include the scalar row conversion as well as native input validation; results depend on hardware, batch size, and formula.

**Scope and correctness.** The compiler is intentionally much smaller than Chalk's symbolic interpreter: it uses a recursive AST-to-expression lowering pass and accepts a restricted set of pure numeric functions, arithmetic, two-argument `min/max`, comparisons in conditional returns, and unary minus. Unsupported syntax/closure state falls back to the scalar function. Non-finite inputs and floating-point errors in the native path also fall back; e.g., NumPy's eager conditional evaluation may evaluate an unused division-by-zero branch, so the scalar fallback preserves the guard. This is for float64 numeric batches with finite values, not full Python semantics: nullable values, exact arbitrary-precision integers, signed-zero behavior, arbitrary loops, side-effecting functions and custom types are not native targets. The frontend cannot submit Python source. The online fraud score retains its original scalar rounding behavior; the batch experiment compares raw scores before rounding.

The useful lesson is that **the AST is only a representation**. The acceleration comes from lowering it to typed column operations, reducing interpreter calls and Python object creation per row.

### Beyond whole-resolver fallback: partition by control flow

Chalk's [public resolver interpreter demo](https://chalk.ai/demos/resolver-interpreter) describes Python execution when a resolver cannot be fully lowered. This raises an interesting question: what if the incompatible code is only reached by a small subset of rows? A generic compiler bail-out can make the common case slow along with the rare case.

MiniChalk now includes a separate **selective fallback** experiment. It identifies a supported numeric guard and one compilable return arm, then:

1. Evaluates the guard as a native boolean mask.
2. Gathers the rows routed to the native arm and computes them as columns.
3. Calls the original Python resolver only for rows routed to the unsupported arm.
4. Scatters both outputs to their original row positions. If native evaluation fails, the batch falls back **before** any Python rows execute.

```python
def decision_score(score: float, spend: float, needs_review: float) -> float:
    if needs_review >= 0.5:
        return review_policy(score, spend)
    return min(100.0, score + 0.001 * spend)
```

The example review policy is a simple, pure helper outside **MiniChalk's** small compiler subset; it simulates a legacy/custom rule rather than a live vendor call. Chalk supports much more Python, including many math functions, so this is not a claim that its compiler would reject the exact example or that its production engine lacks this optimization.

Run from the Symbolic execution page using **Run selective benchmark**, or:

```sh
cd backend
uv run python ../benchmarks/selective.py --rows 100000 --repeats 7
```

Recorded sample: [benchmarks/selective_results.json](benchmarks/selective_results.json).

| Review rate | Python rows | Full Python median | Selective median | Speedup |
| ---: | ---: | ---: | ---: | ---: |
| 0% | 0 | 43.78 ms | 1.22 ms | 35.92× |
| 1% | 1,000 | 35.94 ms | 3.94 ms | 9.13× |
| 10% | 10,000 | 52.09 ms | 10.96 ms | 4.75× |
| 50% | 50,000 | 76.65 ms | 41.25 ms | 1.86× |
| 100% | 100,000 | 73.46 ms | 83.34 ms | 0.88× |

Every comparison used the same synthetic input columns, original Python scoring function and review helper. Maximum absolute output error was zero in the sample. Compilation and data generation are excluded; mask, gather/scatter and scalar row-conversion overhead are included. No result is a measurement of Chalk's performance.

The tradeoff is branch divergence and data movement: when Python-only rows dominate, partitioning provides little benefit. A real optimizer would need to estimate guard selectivity, transfer/conversion costs and the overhead of invoking the Python runtime; it also needs a rigorous purity and exception-ordering contract. Our toy accepts trusted pure float64 functions with one top-level conditional and does not attempt to optimize arbitrary side effects, nested incompatible arms or dynamically typed values. A native numerical failure deoptimizes the whole batch, before any scalar fallback calls.

### Research lab: dependency-aware read racing

Can the dependency graph reduce the number of speculative database requests without materially increasing end-to-end tail latency? A seeded simulation compares a graph-aware policy with historical p95 racing and tuned global/per-plan fixed thresholds. On a modeled mixed workload of 400,000 queries, it avoids 24.6% of duplicate reads versus global p95 racing, with a 0.0075 ms increase in the slower plan's p99. These are simulated latencies, not actual DynamoDB or Chalk measurements. See the [experiment, baselines, and limitations](docs/critical-path-racing.md).

### Tracing and statistics

Every executed query records an ID, requested outputs, entity, parameters, UTC timestamps, monotonic duration, graph, feature statuses, cache decisions, compute start/end offsets, errors, and results. SQLite retains the most recent 1,000 traces across restarts. Cache contents reset on restart. Overview statistics use only those persisted traces; cache bypass spans are excluded from the cache lookup denominator. Null statistics display dashes before any observations exist.

Timeline bars show active computation, not dependency/lock/permit waits. Cache hits have zero compute duration and appear as narrow markers. The highlighted path is the longest DAG path weighted by observed compute durations, excluding waiting and persistence. It is **not** a general wall-clock critical-path analysis under resource contention. Durations include cooperative I/O within the function. Trace JSON contains per-feature errors and the full plan.

## API

| Method | Endpoint | Behavior |
| --- | --- | --- |
| GET | `/api/health` | SQLite connectivity, demo reference time, artificial delay |
| GET | `/api/entities` | Seeded entities |
| GET | `/api/features` | Registry metadata |
| GET | `/api/features/{name}` | Definition metadata |
| GET | `/api/features/{name}/graph` | Actual transitive plan |
| POST | `/api/plan` | Multi-output plan without execution |
| POST | `/api/query` | Execute and persist a trace |
| POST | `/api/symbolic/benchmark` | Compare scalar and native batch execution on synthetic feature columns |
| POST | `/api/symbolic/selective-benchmark` | Sweep unsupported-branch rates and compare whole-resolver versus selective fallback |
| GET | `/api/traces?limit=100` | Recent traces (1–1,000) |
| GET | `/api/traces/{id}` | Complete trace |
| GET | `/api/stats` | Observed metrics |
| POST | `/api/cache/invalidate` | Invalidate feature + dependents and/or entity |

```sh
curl -s http://localhost:8000/api/query \
  -H 'Content-Type: application/json' \
  -d '{"entity_id":"usr_nova","features":["user.fraud_score"],"bypass_cache":false,"timeout_seconds":5}'
```

## Verification and benchmarks

```sh
make test
make types        # export OpenAPI and regenerate frontend schema types
make check        # Python lint, TypeScript, ESLint, production build
make benchmark    # 20 observations per mode per workload
```

The engine suite (16 passing tests) covers registry errors, deterministic graphs, diamond/shared/multiple/disconnected outputs, a two-event concurrency rendezvous, bounded execution, dependency ordering, failures, strict output validation, timeout/cancellation cleanup, TTLs with a fake clock, entity/parameter key isolation, single-flight coalescing, value isolation, capacity, invalidation fencing, and a persisted end-to-end fraud query.

`benchmarks/run.py` compares the same DAG with a compute semaphore of one (sequential) and eight (concurrent), with cold and warm caches. It reports median, nearest-rank P95, executed features, observed hit rate, and speedup. Artificial 120ms I/O and local SQLite without artificial delays are separate workloads; SQLite itself uses one worker connection and can serialize local reads. Trace persistence and HTTP/frontend overhead are excluded. Warm-up is excluded from warm measurements. See [recorded results](benchmarks/results.json); rerun on your machine. These are educational single-process measurements, not production latency claims.

## Engineering tradeoffs and limits

- **DAG rather than handwritten orchestration:** explicit dependencies enable validation, deterministic planning, shared-work elimination, and an inspectable execution graph. The current graph is small and static; very deep graphs need iterative planning and task-count limits.
- **asyncio rather than threads for feature execution:** I/O branches overlap with structured lifetime management. CPU-bound work would require process workers or compiled/vectorized compute; untrusted feature code must not run in this process.
- **Exactly once within a query:** a node has one task, and all consumers await that task. Cross-query coalescing is local and only for successful cached computations; it is not a distributed exactly-once guarantee.
- **Bounded compute, bounded memory cache:** permits apply across concurrent queries. There is no global query admission control; high request volume can still create many waiting tasks. Cache values are mutable JSON copied at the boundary.
- **SQLite and one process:** source reads are off the event loop, but one connection serializes database work. Trace writes have an async lock. There is no multi-replica shared cache, distributed scheduling, durable work queue, or snapshot transaction across multiple feature reads.
- **Historical correctness:** real point-in-time features need event and ingestion timestamps, consistent as-of reads, late-arrival policies, historical definitions, and leakage-free joins. A frozen demo clock alone does not supply those guarantees.
- **Distributed execution:** needs partitioned ownership, shared cache/version namespaces, distributed coalescing/leases, retries and idempotency, admission/backpressure, cancellation protocols, and trace context propagation. Local asyncio locks cannot coordinate multiple replicas.
- **Observability cost:** listing traces returns full JSON and computing stats scans up to 1,000 records. Suitable for a demo; larger systems need indexed summaries, pagination, retention policy, and telemetry backends.
