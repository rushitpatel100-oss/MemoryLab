"""Run the standalone evaluation studio from a terminal; keyword-only by default."""
import argparse
import json
from pathlib import Path

from evaluation_studio import Profile, evaluate, load_dataset, save_report
from runtime_config import load_runtime_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--mode", choices=["keyword","semantic","hybrid"], action="append")
    parser.add_argument("--model", action="append", help="Optional installed chat model; omit for retrieval-only")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--minimum-score", type=float, default=.25)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    try:
        config = load_runtime_config()
        data,digest = load_dataset(args.dataset.read_bytes() if args.dataset else None)
        profiles = [Profile(mode, model, args.top_k, args.minimum_score)
                    for mode in (args.mode or ["keyword"]) for model in (args.model or [None])]
        report = evaluate(data,digest,profiles,settings=config.ollama)
        print(json.dumps(report["profiles"], indent=2))
        if args.save:
            print("Saved:", save_report(report))
        return int(any(p["metrics"]["errors"] for p in report["profiles"]))
    except (ValueError,OSError) as exc:
        print("Evaluation failed:",exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
