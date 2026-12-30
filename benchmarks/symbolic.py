"""Benchmark the actual MiniChalk risk formula on synthetic float64 feature columns.

Run from backend: uv run python ../benchmarks/symbolic.py
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.features.symbolic_demo import benchmark  # noqa: E402




if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[1, 1000, 100000])
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.rows) < 1 or args.repeats < 2:
        parser.error("Use positive row counts and at least two repeats")
    result = benchmark(args.rows, args.repeats)
    text = json.dumps(result, indent=2)
    print(text)
    if args.output:
        args.output.write_text(text + "\n")
