"""Non-interactive Q2 commands. Keep record details opt-in."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys

from . import reconcile, native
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
        if result['date']:
            result['valuation'] = data.market.query('balances',day=result['date'])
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
    if not observations:
        print("No dated references loaded. Reader exports omit institution evidence.")
    attention = Counter((o["date"], o["source"], o["measure"], o["status"])
                        for o in observations if o["status"] in ("difference", "conflict"))
    if attention:
        print("Reference dates to review")
        for group, count in sorted(attention.items()):
            print(f"{count:6} ", *group)


def create_command(argv):
    parser = argparse.ArgumentParser(prog="q2 create")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    native.create(args.destination)
    print("Created an empty Q2 file.")


def import_command(argv):
    parser = argparse.ArgumentParser(prog="q2 import")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--references", type=Path)
    args = parser.parse_args(argv)
    native.import_file(args.source, args.destination, args.references)
    with native.open_file(args.destination) as db:
        count = db.execute("SELECT count(*) FROM source_records").fetchone()[0]
        findings = db.execute("SELECT count(*) FROM import_findings").fetchone()[0]
        print(f"Imported {count:,} source records. {findings:,} findings for review.")
        if db.execute('SELECT kind FROM import_batches').fetchone()[0] == 'export':
            print("Reader exports omit institution evidence.")


def upgrade_command(argv):
    parser = argparse.ArgumentParser(prog="q2 upgrade")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    native.upgrade(args.source, args.destination)
    print("Upgraded and verified the new Q2 file.")


def copy_command(argv, *, restore=False):
    parser = argparse.ArgumentParser(prog="q2 restore" if restore else "q2 backup")
    parser.add_argument("source", type=Path, help="standalone Q2 file")
    parser.add_argument("destination", type=Path, help="new Q2 file")
    args = parser.parse_args(argv)
    native.backup(args.source, args.destination)
    print("Restored and verified the Q2 file." if restore else "Created and verified the backup.")


COMMANDS = {"reconcile": reconcile_command, "create": create_command, "import": import_command,
            "upgrade": upgrade_command,
            "backup": copy_command, "restore": lambda args: copy_command(args, restore=True)}


def run(argv):
    try:
        COMMANDS[argv[0]](argv[1:])
    except (BackupError, ValueError, OSError, sqlite3.Error) as exc:
        if isinstance(exc, FileExistsError):
            message = "Destination or journal already exists. Choose a new path."
        elif isinstance(exc, (OSError, sqlite3.Error)):
            message = "Cannot read or write the file. Check the path and permissions."
        else:
            message = str(exc)
        print(f"Q2 could not complete {argv[0]}. {message}", file=sys.stderr)
        return 1
    return 0
