"""Run from backend: uv run python ../benchmarks/critical_path_racing.py."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.experiments.critical_path_racing import benchmark  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--queries", type=int, default=200_000)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--tail-rate", type=float, default=0.03)
    args = parser.parse_args()
    print(json.dumps(benchmark(args.queries, args.seed, args.tail_rate), indent=2))
