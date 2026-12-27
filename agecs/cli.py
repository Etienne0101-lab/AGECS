"""CLI: python -m agecs <command> --root PATH [--deterministic]

Exit codes: 0 success, 2 validation failure, 3 ledger verification
failure, 4 inference unavailable with stub fallback applied
(informational; answer still printed), 5 config error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .canonical import canonical_json
from .config import ConfigError, load_config
from .db import init_db
from .evidence.ingest import ingest_file, ingest_text
from .inference.registry import ModelPolicyError
from .ledger import LedgerError
from .mcax.bridge import Bridge
from .mcax.domains import SEED_DOMAINS
from .memory.store import MemoryStore
from .ops import benchmark as benchmark_op
from .ops import capabilities as capabilities_op
from .ops import compact as compact_op
from .ops import export as export_op
from .ops import verify_ledger as verify_op
from .orchestration.state_machine import OrchestrationError, run_query
from .orchestration.trace import get_trace
from .server import serve
from .validator import ValidationError


def _add_common(parser, deterministic=True):
    parser.add_argument("--root", default="./data",
                        help="data root directory (default ./data)")
    if deterministic:
        parser.add_argument("--deterministic", action="store_true",
                            help="fixed clock; byte-identical ledger hashes")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agecs",
        description="AGECS — air-gapped edge cognitive substrate "
                    "(MCA-X aligned, zero-dependency)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="initialize (idempotent)")
    _add_common(p)
    p = sub.add_parser("ingest", help="ingest a file as evidence + memory")
    _add_common(p)
    p.add_argument("--file", required=True)
    p.add_argument("--domain", default=None)
    p.add_argument("--source-type", default="file")
    p.add_argument("--source-id", default=None)
    p.add_argument("--epistemic-status", default="OBSERVED")
    p = sub.add_parser("ingest-text", help="ingest text as evidence + memory")
    _add_common(p)
    p.add_argument("--text", required=True)
    p.add_argument("--domain", default=None)
    p.add_argument("--source-id", default=None)
    p.add_argument("--epistemic-status", default="OBSERVED")
    p = sub.add_parser("query", help="run the five-stage orchestration")
    _add_common(p)
    p.add_argument("--question", required=True)
    p.add_argument("--domain", default=None)
    p.add_argument("--model", default=None,
                   help="requested model id (Gemma is hard-excluded)")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("trace", help="show a reasoning trace")
    _add_common(p)
    p.add_argument("--trace-id", required=True)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("verify-ledger", help="verify the provenance chain")
    _add_common(p)
    p.add_argument("--full", action="store_true",
                   help="full-chain verify (default: checkpointed)")
    p = sub.add_parser("export", help="export MCA-X NDJSON records")
    _add_common(p)
    p.add_argument("--out", required=True)
    p = sub.add_parser("import-mcax", help="import MCA-X NDJSON records")
    _add_common(p)
    p.add_argument("--in", dest="in_path", required=True)
    p = sub.add_parser("compact", help="archive/prune, ledger-preserving")
    _add_common(p)
    p.add_argument("--keep-recent", type=int, default=1000)
    p = sub.add_parser("serve", help="localhost inspection server")
    _add_common(p)
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--allow-writes", action="store_true")
    p.add_argument("--allow-trace", action="store_true",
                   help="allow query trace writes (default read-only)")
    p = sub.add_parser("sync", help="push queued records to MCA-X backend "
                                    "(explicit opt-in; offline-safe)")
    _add_common(p)
    p.add_argument("--limit", type=int, default=100)
    p = sub.add_parser("domains", help="list the 14 MCA-X domains")
    _add_common(p, deterministic=False)
    p = sub.add_parser("capabilities", help="runtime capability report")
    _add_common(p)
    p = sub.add_parser("benchmark", help="local measured timings")
    _add_common(p)
    p.add_argument("--records", type=int, default=1000)
    p.add_argument("--queries", type=int, default=50)
    sub.add_parser("version", help="print version")
    return parser


def _open(args):
    config = load_config(args.root,
                         deterministic=getattr(args, "deterministic", False))
    clock = config.clock()
    conn = init_db(config.root, clock)
    store = MemoryStore(conn, clock, config.tenant_id)
    return config, clock, conn, store


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "version":
            print(__version__)
            return 0
        if args.command == "domains":
            for d in SEED_DOMAINS:
                print(f"{d['domain_id']}\t{d['name']}")
            return 0
        if args.command == "benchmark":
            result = benchmark_op.run_benchmark(args.records, args.queries)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0

        config, clock, conn, store = _open(args)
        try:
            if args.command == "init":
                print(f"initialized {config.db_path} "
                      f"(domains={len(SEED_DOMAINS)}, air-gapped default)")
                return 0
            if args.command == "ingest":
                if args.source_type != "file":
                    raise ValidationError(
                        "ingest supports --source-type file; "
                        "use ingest-text for text")
                result = ingest_file(store, args.file, domain_id=args.domain,
                                     source_id=args.source_id,
                                     epistemic_status=args.epistemic_status)
                print(canonical_json(
                    {"evidence_id": result["evidence_id"],
                     "record_id": result["record"]["record_id"],
                     "domain_id": result["record"]["domain_id"]}))
                return 0
            if args.command == "ingest-text":
                result = ingest_text(store, args.text, domain_id=args.domain,
                                     source_id=args.source_id,
                                     epistemic_status=args.epistemic_status)
                print(canonical_json(
                    {"evidence_id": result["evidence_id"],
                     "record_id": result["record"]["record_id"],
                     "domain_id": result["record"]["domain_id"]}))
                return 0
            if args.command == "query":
                answer = run_query(conn, clock, config, args.question,
                                   domain_id=args.domain,
                                   requested_model=args.model)
                fallback = answer.pop("inference_fallback", False)
                answer.pop("committed_record_id", None)
                if args.json:
                    print(canonical_json(answer))
                else:
                    print(answer["answer"])
                    for citation in answer["citations"]:
                        print(f"  [{citation['record_id']}] "
                              f"source={citation['source_id']} "
                              f"epistemic={citation['epistemic_status']}")
                    print(f"  trace={answer['trace_id']} "
                          f"model={answer['model_id']} "
                          f"abstained={answer['abstained']}")
                return 4 if fallback else 0
            if args.command == "trace":
                trace = get_trace(conn, args.trace_id)
                if args.json:
                    print(canonical_json(trace))
                else:
                    for step in trace["steps"]:
                        print(f"{step['sequence_no']}. {step['stage']} "
                              f"[{step['status']}] model={step['model_id']}")
                return 0
            if args.command == "verify-ledger":
                result = verify_op.verify(conn, full=args.full)
                print(canonical_json(result))
                return 0 if result["ok"] else 3
            if args.command == "export":
                count = export_op.export_to_file(store, args.out)
                print(f"exported {count} record(s) to {args.out}")
                return 0
            if args.command == "import-mcax":
                count = export_op.import_from_file(store, args.in_path)
                print(f"imported {count} record(s) from {args.in_path}")
                return 0
            if args.command == "compact":
                result = compact_op.compact(conn, clock, args.keep_recent)
                print(canonical_json(result))
                return 0
            if args.command == "serve":
                if args.port is not None:
                    config.port = args.port
                serve(config.root, config, clock,
                      allow_writes=args.allow_writes,
                      allow_trace=args.allow_trace)
                return 0
            if args.command == "sync":
                bridge = Bridge(conn, clock, config, store)
                result = bridge.push(limit=args.limit)
                print(canonical_json(result))
                return 0
            if args.command == "capabilities":
                print(json.dumps(
                    capabilities_op.capabilities(conn, config),
                    indent=2, sort_keys=True))
                return 0
        finally:
            conn.close()
    except (ValidationError, ModelPolicyError, OrchestrationError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except LedgerError as e:
        print(f"ledger error: {e}", file=sys.stderr)
        return 3
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 5
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
