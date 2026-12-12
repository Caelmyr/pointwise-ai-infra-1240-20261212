from __future__ import annotations

import argparse
import json
from pathlib import Path

from .http_api import make_server
from .invariant_replay import benchmark, replay_probe
from .workbench import Workbench, completion_preview, demo_payload


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nhwatch",
        description="Ammonia zero-water diagnosis and outlet release",
        allow_abbrev=False,
    )
    parser.add_argument("--db", default=":memory:")
    parser.add_argument(
        "--strategy",
        choices=["strict-hold", "conditional"],
        default=None,
        help="persist the release strategy used by review, permits and dispatch",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="run the normal and evidence-gap path")
    demo.add_argument("--strategy", choices=["strict-hold", "conditional"], default=None)
    run = commands.add_parser("run", help="alias for demo")
    run.add_argument("--strategy", choices=["strict-hold", "conditional"], default=None)
    bench = commands.add_parser("bench", help="measure the diagnosis baseline")
    bench.add_argument("--items", type=int, default=500)
    fuzz = commands.add_parser("fuzz", help="run deterministic replay checks")
    fuzz.add_argument("--cases", type=int, default=8)
    serve = commands.add_parser("serve", help="serve the HTTP API")
    serve.add_argument("--port", type=int, default=24605)
    serve.add_argument("--host", default="127.0.0.1")
    snapshot = commands.add_parser("snapshot", help="read a persisted batch")
    snapshot.add_argument("batch_id")
    policy = commands.add_parser("policy", help="read or persist the release strategy")
    policy.add_argument(
        "--set",
        dest="set_strategy",
        choices=["strict-hold", "conditional"],
        default=None,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    strategy = getattr(args, "strategy", None) or args.__dict__.get("set_strategy")
    if args.command in {"demo", "run"}:
        with Workbench(args.db, strategy=strategy) as workbench:
            payload = demo_payload(workbench)
            payload["completion_preview"] = completion_preview(workbench)
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if args.command == "bench":
        print(json.dumps(benchmark(args.items), sort_keys=True))
        return 0
    if args.command == "fuzz":
        payload = replay_probe(cases=args.cases)
        print(json.dumps(payload, sort_keys=True))
        return 0
    if args.command == "snapshot":
        with Workbench(args.db) as workbench:
            payload = workbench.snapshot(args.batch_id)
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if args.command == "policy":
        with Workbench(args.db) as workbench:
            if args.set_strategy is not None:
                payload = workbench.select_strategy(args.set_strategy)
            else:
                payload = workbench.policy()
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    with Workbench(args.db, strategy=strategy) as workbench:
        server = make_server(workbench, args.port, args.host)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
