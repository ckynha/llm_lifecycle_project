"""Command line entry points for the evaluation pipeline."""

import argparse
import json
import sys

from app.ollama import BackendError
from pipeline.core import evaluate, prepare, publish, validate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("run", "prepare", "evaluate", "validate", "publish"))
    parser.add_argument("--run-key", required=True)
    parser.add_argument("--variant")
    parser.add_argument("--mode", choices=("ollama", "fixture"), default="ollama")
    parser.add_argument("--scenario", choices=("pass", "fail"), default="pass")
    parser.add_argument("--runtime-dir")
    parser.add_argument("--through", choices=("prepare", "evaluate", "validate", "publish"), default="publish")
    args = parser.parse_args()
    if args.step in ("run", "prepare") and not args.variant:
        parser.error("--variant is required for prepare and run")
    try:
        if args.step in ("run", "prepare"):
            result = prepare(args.variant, args.run_key, args.mode, args.scenario, args.runtime_dir)
        if args.step == "evaluate" or (args.step == "run" and args.through != "prepare"):
            result = evaluate(args.run_key, args.runtime_dir)
        if args.step == "validate" or (args.step == "run" and args.through in ("validate", "publish")):
            result = validate(args.run_key, args.runtime_dir)
        if args.step == "publish" or (args.step == "run" and args.through == "publish"
                                      and result["status"] == "PASS"):
            result = publish(args.run_key, args.runtime_dir)
        print(json.dumps(result, ensure_ascii=False))
        return 2 if result.get("status") == "FAIL" else 0
    except (ValueError, OSError, BackendError, RuntimeError) as error:
        print(f"Pipeline failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
