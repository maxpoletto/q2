"""Non-interactive Q2 commands. Keep record details opt-in."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from . import reconcile
from .quicken import BackupError
from .snapshot import load


def reconcile_command(argv):
    parser = argparse.ArgumentParser(prog="q2 reconcile")
    parser.add_argument("file", type=Path)
    parser.add_argument("--references", type=Path)
    parser.add_argument("--as-of", metavar="YYYY-MM-DD")
    parser.add_argument("--json", action="store_true", help="print private record-level results")
    args = parser.parse_args(argv)
    data = load(args.file, args.references)
    result = reconcile.as_of(data, args.as_of)
    observations = list(reconcile.records(data, "observations"))
    if args.json:
        result["accounts"] = list(reconcile.records(data, "accounts"))
        result["positions"] = list(reconcile.records(data, "positions"))
        result["reference_dates"] = sorted({r["date"] for r in observations})
        print(json.dumps(result, allow_nan=False))
        return
    print("Register through", result["date"] or "no dated activity")
    print(len(result["cash"]), "accounts,", len(result["holdings"]), "positions with activity,",
          len(result["lots"]), "historical lots")
    for code, count in sorted(Counter(f["code"] for f in result["findings"]).items()):
        print(f"{count:6}  {code}")
    print(len(result["observations"]), "references at this cutoff,", len(observations), "across all dates")
    for group, count in sorted(Counter((o["source"], o["measure"], o["status"])
                                       for o in result["observations"]).items()):
        print(f"{count:6} ", *group)
    if not result["observations"]:
        print("No reference at this cutoff. Internal checks only.")


COMMANDS = {"reconcile": reconcile_command}


def run(argv):
    try:
        COMMANDS[argv[0]](argv[1:])
    except (BackupError, ValueError, OSError) as exc:
        message = "Cannot access file" if isinstance(exc, OSError) else str(exc)
        print(f"Q2 could not complete {argv[0]}. {message}", file=sys.stderr)
        return 1
    return 0
