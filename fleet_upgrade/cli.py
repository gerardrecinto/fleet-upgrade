import argparse
import json
import sys

from . import plan as planmod


def main(argv=None):
    p = argparse.ArgumentParser(prog="fleetctl", description="Plan Kubernetes upgrades across a fleet")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("plan")
    s.add_argument("fleet")
    s.add_argument("--target", required=True, help="target minor version, e.g. 1.32")
    s.add_argument("--max-parallel", type=int, default=2)
    s.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        with open(args.fleet, encoding="utf-8") as f:
            fleet = json.load(f)
        result = planmod.plan(fleet, args.target, args.max_parallel)
    except (ValueError, KeyError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        if not result["hops"]:
            print(result.get("note", "nothing to do"))
            return 0
        for h in result["hops"]:
            print(f"hop to {h['to']}")
            for i, w in enumerate(h["waves"], 1):
                names = ", ".join(c["cluster"] for c in w["clusters"])
                print(f"  wave {i} ({w['category']}, soak {w['soak_hours']}h): {names}")
        print(f"estimated {result['hours']} hours end to end")
        for hop, cluster, why in planmod.blockers(result):
            print(f"BLOCKED {hop} {cluster}: {why}")
    return 1 if result["blocked"] else 0
