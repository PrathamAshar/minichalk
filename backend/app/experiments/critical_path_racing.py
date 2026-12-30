"""Slack-aware read racing on a fan-out / fan-in feature dependency graph.

A and B start simultaneously; the result needs both. A is a database read.
A hedge is a duplicate of A. A fixed strategy races at A's historical p95.
A graph-aware strategy can defer the hedge when B is still outstanding,
but releases it if B finishes sooner than its historically estimated bound.

This is a seeded discrete-event model, not a measurement of DynamoDB or Chalk.
"""

from __future__ import annotations

import numpy as np


def race(
    primary: np.ndarray,
    secondary: np.ndarray,
    sibling: np.ndarray,
    trigger: np.ndarray,
) -> dict:
    duplicated = primary > trigger
    read_finish = np.where(duplicated, np.minimum(primary, trigger + secondary), primary)
    query_finish = np.maximum(read_finish, sibling)
    return {
        "duplicate_reads": int(duplicated.sum()),
        "duplicate_pct": round(float(100 * duplicated.mean()), 4),
        "query_p50_ms": round(float(np.percentile(query_finish, 50)), 4),
        "query_p95_ms": round(float(np.percentile(query_finish, 95)), 4),
        "query_p99_ms": round(float(np.percentile(query_finish, 99)), 4),
        "query_p999_ms": round(float(np.percentile(query_finish, 99.9)), 4),
        "read_p99_ms": round(float(np.percentile(read_finish, 99)), 4),
    }


def latency_samples(rng: np.random.Generator, n: int, scenario: str, tail_rate: float):
    primary = rng.lognormal(np.log(1.3), 0.30, n)
    second = rng.lognormal(np.log(1.3), 0.30, n)
    tail = rng.random(n) < tail_rate
    primary += tail * rng.lognormal(np.log(8), 0.65, n)
    second += (rng.random(n) < tail_rate) * rng.lognormal(np.log(8), 0.65, n)
    if scenario == "correlated":
        incident = rng.random(n) < 0.03
        penalty = incident * rng.lognormal(np.log(5), 0.3, n)
        primary += penalty
        second += penalty
    if scenario == "fast-sibling":
        sibling = rng.lognormal(np.log(0.8), 0.25, n)
    elif scenario in ("slow-sibling", "correlated"):
        sibling = rng.lognormal(np.log(8), 0.15, n)
    elif scenario == "mixed-sibling":
        sibling = rng.lognormal(np.log(1.0), 0.3, n)
        sibling += (rng.random(n) < 0.5) * 7.0
    else:
        raise ValueError(scenario)
    return primary, second, sibling


def graph_trigger(
    sibling_completion: np.ndarray,
    fixed_trigger: float,
    sibling_lower_quantile: float,
    duplicate_median: float,
) -> np.ndarray:
    # Two events are visible at runtime: the original hedge timer and completion
    # of B. If B already finished, do not defer. Otherwise schedule the hedge
    # at historical conservative B finish minus typical duplicate service time,
    # or on B completion if it occurs earlier. No per-request future values are
    # used for prediction; min() represents a timer interrupted by an event.
    predicted_latest_start = max(fixed_trigger, sibling_lower_quantile - duplicate_median)
    return np.maximum(fixed_trigger, np.minimum(predicted_latest_start, sibling_completion))


def tune_threshold(cohorts, p95: float, p99_tolerance: float = 0.05, p999_tolerance: float = 0.1):
    """Fit the largest fixed threshold under per-route training tail constraints."""
    baselines = [race(*cohort, np.full(len(cohort[0]), p95)) for cohort in cohorts]
    best = p95
    for candidate in np.linspace(p95, max(12.0, p95), 61):
        results = [race(*cohort, np.full(len(cohort[0]), candidate)) for cohort in cohorts]
        if all(
            r["query_p99_ms"] <= b["query_p99_ms"] + p99_tolerance
            and r["query_p999_ms"] <= b["query_p999_ms"] + p999_tolerance
            for r, b in zip(results, baselines, strict=True)
        ):
            best = float(candidate)
    return best


def compare_mixed_plans(n: int, seed: int, tail_rate: float) -> dict:
    """Same client and read distribution, two known query plans with different slack."""
    names = ("fast-sibling", "slow-sibling")
    train = [
        latency_samples(np.random.default_rng(seed + 200 + i), 50_000, name, tail_rate)
        for i, name in enumerate(names)
    ]
    holdout = [
        latency_samples(np.random.default_rng(seed + 300 + i), n, name, tail_rate)
        for i, name in enumerate(names)
    ]
    pooled_p95 = float(np.percentile(np.concatenate([x[0] for x in train]), 95))
    tuned_global = tune_threshold(train, pooled_p95)
    route_tuned = [tune_threshold([t], pooled_p95) for t in train]
    report = {
        "p99_train_tolerance_ms": 0.05,
        "p999_train_tolerance_ms": 0.1,
        "fixed_p95_ms": pooled_p95,
        "tuned_global_ms": tuned_global,
        "tuned_per_plan_ms": dict(zip(names, route_tuned, strict=True)),
        "queries_per_plan": n,
        "holdout": {},
    }
    for name, t, held, tuned in zip(names, train, holdout, route_tuned, strict=True):
        a, a2, b = held
        prior = float(np.percentile(t[2], 10))
        typical = float(np.median(t[1]))
        report["holdout"][name] = {
            "fixed_p95": race(a, a2, b, np.full(n, pooled_p95)),
            "tuned_global": race(a, a2, b, np.full(n, tuned_global)),
            "tuned_per_plan": race(a, a2, b, np.full(n, tuned)),
            "graph_aware": race(a, a2, b, graph_trigger(b, pooled_p95, prior, typical)),
        }
    report["total_duplicates"] = {
        mode: sum(route[mode]["duplicate_reads"] for route in report["holdout"].values())
        for mode in report["holdout"][names[0]]
    }
    return report


def benchmark(n: int = 200_000, seed: int = 2027, tail_rate: float = 0.03) -> dict:
    report = {
        "test_queries": n,
        "seed": seed,
        "tail_rate": tail_rate,
        "training_queries": 50_000,
        "scenarios": {},
    }
    for i, scenario in enumerate(["fast-sibling", "slow-sibling", "mixed-sibling", "correlated"]):
        train = latency_samples(np.random.default_rng(seed + i * 11), 50_000, scenario, tail_rate)
        test = latency_samples(np.random.default_rng(seed + i * 11 + 1), n, scenario, tail_rate)
        a, a2, b = test
        p95 = float(np.percentile(train[0], 95))
        p50 = float(np.median(train[1]))
        q10 = float(np.percentile(train[2], 10))
        baseline = race(a, a2, b, np.full(n, p95))
        graph = race(a, a2, b, graph_trigger(b, p95, q10, p50))
        no_hedge = race(a, a2, b, np.full(n, np.inf))
        report["scenarios"][scenario] = {
            "historical_read_p95_ms": round(p95, 4),
            "historical_second_median_ms": round(p50, 4),
            "historical_sibling_p10_ms": round(q10, 4),
            "no_hedge": no_hedge,
            "fixed_p95": baseline,
            "graph_aware": graph,
            "avoided_duplicate_pct": round(
                100 * (1 - graph["duplicate_reads"] / baseline["duplicate_reads"]), 2
            ),
            "p99_change_ms": round(graph["query_p99_ms"] - baseline["query_p99_ms"], 4),
        }
    report["mixed_plans"] = compare_mixed_plans(n, seed, tail_rate)
    return report
