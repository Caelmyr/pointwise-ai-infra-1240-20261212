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
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run the normal and evidence-gap path")
    commands.add_parser("run", help="alias for demo")
    bench = commands.add_parser("bench", help="measure the diagnosis baseline")
    bench.add_argument("--items", type=int, default=500)
    fuzz = commands.add_parser("fuzz", help="run deterministic replay checks")
    fuzz.add_argument("--cases", type=int, default=8)
    serve = commands.add_parser("serve", help="serve the HTTP API")
    serve.add_argument("--port", type=int, default=24605)
    serve.add_argument("--host", default="127.0.0.1")
    snapshot = commands.add_parser("snapshot", help="read a persisted batch")
    snapshot.add_argument("batch_id")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command in {"demo", "run"}:
        with Workbench(args.db) as workbench:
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
    with Workbench(args.db) as workbench:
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
