# Lab: dependency-aware read racing

**Question:** can the query planner reduce the cost of tail-latency mitigation by exposing dependency slack to the database client?

Chalk's [DynamoDB deployment guide](https://docs.chalk.ai/docs/dynamodb-deployment) describes request racing: issue a duplicate read if a read is still outstanding after a configurable delay, suggested to be around p95. This trades extra requests for lower tail latency. Its [architecture guide](https://docs.chalk.ai/docs/architecture) describes feature dependency planning and parallel execution. This lab combines those ideas in an educational model; it does not claim that Chalk lacks this optimization or that it improves Chalk's production performance.

## The policy

Consider two required branches, A (a database read) and B (another feature computation), which start together. The query completes when **both** are done.

- Fixed racing: if A is unfinished at its historical p95, start a second read.
- Dependency-aware racing: if B is still unfinished, defer the duplicate until the earlier of a conservative predicted last useful start or the observed completion of B. Never start earlier than the original p95 timer. If A finishes before that time, cancel the duplicate timer.
- The predicted last useful start is B's historical p10 completion time minus the median duplicate read duration, bounded below by A's p95.

For example, if A's p95 is 2.4 ms but B usually finishes around 8 ms, racing A at 2.4 ms may not improve the final answer. Waiting while B is outstanding avoids some unnecessary duplicates. If B completes early, the timer is interrupted and a hedge can start immediately (subject to the original p95). The simulation represents those events analytically; it does not consult a future completion timestamp when choosing an action in an actual executor.

## Measured simulation results

Run the seeded discrete-event simulation:

```sh
cd backend
uv run python ../benchmarks/critical_path_racing.py --queries 200000 --seed 2027 --tail-rate 0.03
```

Latencies are synthetic lognormal samples with independent long-tail penalties, not actual database requests or measured CPU runtimes. There are 50,000 training observations per plan and 200,000 separate holdout observations per plan. Two equally frequent plans share the same primary and duplicate read distribution, but have fast and slow sibling computations. A tuned fixed threshold is selected on training data with per-plan p99 and p99.9 limits (+0.05 and +0.10 ms versus historical p95 racing); both a single global threshold and a per-plan threshold are tested. The graph-aware policy uses historical quantiles and observed completion events.

| Policy | Extra reads (400k queries) | Fast plan p99 | Slow plan p99 | Slow plan p99.9 |
|---|---:|---:|---:|---:|
| Fixed p95 | 20,508 | 3.8724 ms | 11.3632 ms | 12.8087 ms |
| Tuned global fixed | 20,508 | 3.8724 ms | 11.3632 ms | 12.8087 ms |
| Tuned per-plan fixed | 13,351 | 3.8724 ms | 11.4133 ms | 12.9233 ms |
| Dependency-aware | 15,460 | 3.8724 ms | 11.3707 ms | 12.8490 ms |

The graph-aware policy avoids **24.6% of duplicate requests** relative to global fixed racing (1.2% fewer total modeled reads). Fast-plan p99 and p99.9 are unchanged; slow-plan p99 rises by 0.0075 ms and p99.9 by 0.0403 ms. Per-plan fixed tuning saves even more requests but increases the slow plan's tail more; its held-out p99.9 increase exceeds the training tolerance. Thus this is a tradeoff, not a universal win over tuned policies.

Sensitivity: with 1% simulated latency spikes, the mixed workload avoids 41.5% of duplicate requests relative to fixed p95. With 7% spikes, p95 itself exceeds the estimated useful slack and the graph-aware policy gives no savings. A fast sibling, an unpredictable sibling, or correlated slowdowns similarly reduce the opportunity. See the complete records for [1%](../benchmarks/critical_path_racing_0.01.json), [3%](../benchmarks/critical_path_racing_0.03.json), and [7%](../benchmarks/critical_path_racing_0.07.json).

## What would make it production-worthy?

- Validate against anonymized feature DAG traces and actual database latency/cost, including client/network correlation, throttling, and contention caused by hedges.
- Estimate slack from downstream compute and *all* unfinished branches, rather than just one sibling; calibrate by plan and observe drift.
- Define an explicit deadline or tail-latency budget, bound concurrent hedges, and fall back to ordinary racing when the prediction is unreliable.
- Race only idempotent, semantically equivalent reads under the required consistency/snapshot semantics. Count actual billed work, not just duplicate calls.
- Compare with other adaptive tail-latency policies and evaluate per-plan and end-to-end service-level objectives.

This is a reproducible hypothesis about a real design tradeoff. It is not a live DynamoDB integration, a claim of novelty, or evidence of cost savings for Chalk.
