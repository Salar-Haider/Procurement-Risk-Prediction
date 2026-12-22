"""Command line for Phase 2. Run from the project root."""
import argparse
from pathlib import Path
import sys
from .pipeline import run_bpi, run_ith


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset", choices=["bpi", "ith"])
    p.add_argument("--root", type=Path, default=Path.cwd())
    p.add_argument("--offline", action="store_true", help="Verify and use already downloaded official files.")
    p.add_argument("--memory-gb", type=int, choices=range(1, 9), default=3)
    p.add_argument("--threads", type=int, choices=range(1, 9), default=2)
    args = p.parse_args()
    try:
        fn = run_bpi if args.dataset == "bpi" else run_ith
        fn(args.root.resolve(), args.offline, args.memory_gb, args.threads)
    except Exception as exc:
        print(f"Data pipeline stopped: {exc}", file=sys.stderr)
        print("No model was trained. Check the input files, free disk space and source access.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
