# Validation record

Measured in the supplied WSL workspace on 2026-11-07 with Python 3.14.7. Backend tests and benchmarks ran outside the restricted sandbox: an isolated in-memory aiosqlite connection hangs in that sandbox because its worker-thread callback cannot wake the loop.

## Backend

16 tests passed in 4.25s. Starlette emitted one dependency deprecation warning about its TestClient's httpx integration. No paid services or remote data sources are used.

## Benchmarks

20 measured iterations per mode, excluding HTTP and trace persistence. Full raw results: [benchmarks/results.json](benchmarks/results.json).

| Workload | Mode | Median | P95 | Executed features/query | Cache hit rate |
| --- | --- | ---: | ---: | ---: | ---: |
| Artificial 120ms I/O | Sequential, cold | 250.221 ms | 253.492 ms | 9 | 0% |
| Artificial 120ms I/O | Concurrent, cold | 125.949 ms | 126.915 ms | 9 | 0% |
| Artificial 120ms I/O | Concurrent, warm | 0.244 ms | 0.295 ms | 0 | 100% |
| Local SQLite, no artificial delay | Sequential, cold | 7.040 ms | 9.402 ms | 9 | 0% |
| Local SQLite, no artificial delay | Concurrent, cold | 5.008 ms | 5.714 ms | 9 | 0% |
| Local SQLite, no artificial delay | Concurrent, warm | 0.124 ms | 0.180 ms | 0 | 100% |

Cold concurrency speedup: 1.99× with artificial I/O, 1.41× for this local SQLite workload. These results demonstrate behavior on one machine, not production service latency.

## Frontend and integration

- Strict TypeScript check: passed.
- ESLint: passed without warnings after fixing the PostCSS export.
- Next.js production build: passed with Webpack; all four console routes prerendered successfully.
- npm audit: zero vulnerabilities after a scoped override of the ESLint toolchain's minimatch dependency.
- Chrome desktop (1440 × 1000) and mobile (390 × 844) smoke workflow: passed, with no browser exceptions or mobile document overflow.
- Browser workflow verified all four pages, cache invalidation, cold/warm/bypassed queries, actual I/O overlap, multiple outputs, lower score for the normal entity, feature search, and trace timelines.
- Observed browser workflow values: Nova 95.7, Ada 5.82; cold engine duration 145.21 ms, warm 0.412 ms. These individual observations are separate from the benchmark sample.

Screenshots are saved in [docs/screenshots](docs/screenshots). The optional reusable browser driver is `frontend/scripts/smoke.mjs`.

The documented `make check`, `make types`, and `make dev` commands were verified directly in the repository. The full smoke workflow also passed against `make dev`; its additional observation was 141.43 ms cold and 0.290 ms warm. Development mode can emit a React Flow size warning as a graph unmounts during navigation; screenshots and the mobile overflow check passed.


## Symbolic execution extension (2026-12-29)

- Python 3.12.16, NumPy 2.6.0. All 21 backend tests passed, including native/scalar parity, unsupported syntax, guarded division, constant outputs, shape validation, and the new benchmark endpoint. Existing Starlette TestClient deprecation warning remains.
- Backend Ruff, frontend TypeScript, ESLint, and Next.js production build passed. The new `/symbolic` route was prerendered successfully.
- Production HTTP smoke test: the new page renders, and the Next.js API proxy returns a real benchmark report with matching Python/NumPy outputs. The benchmark does not pollute the live query trace statistics.
- The browser automation script `frontend/scripts/symbolic-smoke.mjs` is included for a local check using Chromium (`CHROME_PATH` override). Full interactive browser testing was unavailable in this cloud workspace: system Chromium had no executable, and the browser download returned HTTP 403. No screenshot or browser-specific claim is included.
- [Recorded benchmark](benchmarks/symbolic_results.json): 100,000 synthetic float64 rows, 7 alternating timed runs, median scalar 119.04604 ms, native 1.9474 ms, 61.13× speedup, maximum absolute difference 0.0. For one row the scalar path was faster. Compilation was measured separately; these are computation timings only, not API/online query latency.

## Guarded selective fallback experiment (2026-12-29)

- All 28 backend tests passed, including the guarded planner, mixed and degenerate batches, unsupported guards, exception behavior and API parity. Backend Ruff, frontend TypeScript, ESLint, and production build passed.
- Production HTTP smoke: the /symbolic page exposes the new experiment and the Next.js API proxy returns all five benchmark cases with exact output parity. Interactive browser automation remains unverified for the same environment limitation noted above.
- [Recorded benchmark](benchmarks/selective_results.json): 100,000 rows at 0%, 1%, 10%, 50%, and 100% fallback; seven alternating runs per case. Median speedups are 35.92×, 9.13×, 4.75×, 1.86×, and 0.88× respectively. Maximum absolute difference was zero in every case. The results are synthetic compute microbenchmarks, not Chalk measurements. Timings vary across runs on shared hardware.

## Live selective fallback console (2026-12-30)

- Added live metric highlights derived directly from the benchmark API response.
- Re-ran all 28 backend tests, strict frontend typecheck, ESLint, and production build successfully.
- Chromium browser smoke on the production Next.js app clicked both benchmark controls and verified output parity, all five selective rates, and no page errors. Captured [the actual live result screen](docs/screenshots/selective-fallback.png); no mock data or image composition was used. In the screenshot's five-run sample, 1% fallback took 45.096 ms versus 2.814 ms (16.02×), with zero maximum absolute error for all rates.
- Reproduce the screenshot with both services running: `cd frontend && CHROME_PATH=/path/to/chromium node scripts/selective-screenshot.mjs`.
