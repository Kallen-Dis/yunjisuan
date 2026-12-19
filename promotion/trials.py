"""Collect raw, paired traces. No scoring decisions depend on model text."""
import argparse
import json
from pathlib import Path
from .data import Catalog
from .engine import Session, SESSION_STRATEGIES
from .model import Model
from .scenarios import CASES, MODEL_CASES
from .reuse import History


def run(case, strategy, model, budget=None, roles=None):
    catalog = Catalog()
    session = Session(catalog, catalog.defaults, model, strategy, budget or case.budget)
    if roles is not None:
        if strategy != "reuse":
            raise ValueError("仅历史复用策略支持分项开关")
        session.history = History(catalog, roles)
    session.start()
    for event in case.events:
        session.apply_event(event)
    session.finish()
    return session


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--local-model")
    parser.add_argument("--strategies", nargs="+", choices=SESSION_STRATEGIES, default=SESSION_STRATEGIES)
    parser.add_argument("--cases", nargs="+", choices=CASES, help="指定复测案例，默认使用预设实验组")
    args = parser.parse_args()
    if args.cases and len(set(args.cases)) != len(args.cases):
        parser.error("复测案例不能重复")
    if len(set(args.strategies)) != len(args.strategies):
        parser.error("调度策略不能重复")
    model = Model.from_env(not args.local_model, args.local_model)
    args.out.mkdir(parents=True, exist_ok=False)
    for key in args.cases or (MODEL_CASES if args.local_model else CASES):
        for strategy in args.strategies:
            session = run(CASES[key], strategy, model)
            path = session.trace.write(args.out)
            record = {"case": key, "strategy": strategy, "trace": path.relative_to(args.out).as_posix(),
                      "final": session.final_id, **session.metrics()}
            with (args.out / "runs.jsonl").open("a", encoding="utf-8") as stream:
                print(json.dumps(record, ensure_ascii=False), file=stream)
            print(key, strategy, record["turns"], record["total_tokens"], record["failed_model_calls"], flush=True)


if __name__ == "__main__":
    main()
