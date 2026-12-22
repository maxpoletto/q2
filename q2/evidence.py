"""Read dated evidence without turning statement rows into ledger movements."""

from collections import defaultdict
import csv
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from pathlib import Path
import re

from .quicken import _date, decimal_value
from .reconcile import cutoff, decimal_text, records, table


FIELDS = "date account_id position_id measure currency value places"
COLUMNS = FIELDS + " source source_key"
RESULTS = COLUMNS + " calculated delta status reason"


def institution(db):
    """Read only mapped amounts and identifiers from the attached backup."""
    def columns(name):
        return {r[1] for r in db.execute(f"PRAGMA src.table_info({name})")}

    def observation(account, when, measure, value, key, position=None):
        return dict(zip(COLUMNS.split(), [
            _date(when), str(account), str(position) if position is not None else None,
            measure, currencies.get(account) if measure != "units" else None,
            decimal_text(decimal_value(value)) if value is not None else None,
            None, "institution", key,
        ], strict=True))

    currencies = dict(db.execute("SELECT id, currency FROM accounts"))
    accounts = columns("ZACCOUNT")
    for key, stamp, field in [
        ("ledger", "ZONLINEBANKINGLEDGERBALANCEDATE", "ZONLINEBANKINGLEDGERBALANCEAMOUNT"),
        ("closing", "ZSTATEMENTENDTIMESTAMP", "ZSTATEMENTCLOSINGBALANCE"),
    ]:
        if {stamp, field} <= accounts:
            for account, when, amount in db.execute(f"""
                SELECT Z_PK,{stamp},{field} FROM src.ZACCOUNT
                WHERE ZDELETIONCOUNT=0 AND {stamp} IS NOT NULL ORDER BY Z_PK
            """):
                yield observation(account, when, "cash" if key == "ledger" else key,
                                  amount, f"{key}:{account}")

    if not columns("ZFISTATEMENT"):
        return
    statements = {}
    for key, account, when, cash in db.execute("""
        SELECT Z_PK,ZACCOUNT,ZDATEASOF,ZAVAILCASH FROM src.ZFISTATEMENT
        WHERE ZDELETIONCOUNT=0 AND ZDATEASOF IS NOT NULL ORDER BY Z_PK
    """):
        statements[key] = account, when
        yield observation(account, when, "available", cash, f"available:{key}")

    if not columns("ZFIPOSITION"):
        return
    mapping = defaultdict(set)
    for pid, account, kind, identifier in db.execute("""
        SELECT p.id,p.account_id,s.type,s.identifier FROM positions p
        JOIN security_ids s ON s.security_id=p.security_id
        UNION SELECT id,account_id,identifier_type,identifier FROM positions
    """):
        if identifier and kind:
            mapping[account, kind, identifier].add(pid)
    for key, statement, kind, identifier, units in db.execute("""
        SELECT Z_PK,ZFISTATEMENT,ZUNIQUEIDTYPE,ZUNIQUEID,ZUNITS FROM src.ZFIPOSITION
        WHERE ZDELETIONCOUNT=0 ORDER BY Z_PK
    """):
        if statement not in statements:
            continue
        account, when = statements[statement]
        ids = mapping[account, kind, identifier]
        yield observation(account, when, "units", units, f"position:{key}",
                          next(iter(ids)) if len(ids) == 1 else None)


def report(path):
    """Accept explicit, normalized report rows. No inferred account mappings."""
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != FIELDS.split():
            raise ValueError("Unexpected reference columns")
        for number, row in enumerate(reader, 2):
            if None in row or None in row.values():
                raise ValueError(f"Malformed reference row {number}")
            day = cutoff(row["date"])
            measure = row["measure"]
            places = row["places"]
            if (measure not in ("cash", "units", "basis")
                    or not row["account_id"].isdigit()
                    or (measure == "cash" and row["position_id"])
                    or (measure != "cash" and not row["position_id"].isdigit())
                    or (measure == "units" and row["currency"])
                    or (measure != "units" and not row["currency"])
                    or not re.fullmatch(r"-?[0-9]{1,36}(?:\.[0-9]{1,18})?", row["value"])
                    or (places and (not places.isdigit() or int(places) > 18))):
                raise ValueError(f"Invalid reference row {number}")
            value = Decimal(row["value"])
            if places and -value.as_tuple().exponent > int(places):
                raise ValueError(f"Value exceeds declared precision on row {number}")
            yield dict(row, date=day, value=decimal_text(value), places=int(places) if places else None,
                       position_id=row["position_id"] or None, currency=row["currency"] or None,
                       source="report", source_key=f"row:{number}")


def _compare(obs, accounts, positions, history):
    aid, pid, measure = obs["account_id"], obs["position_id"], obs["measure"]
    account = accounts.get(aid)
    if not account or (measure in ("units", "basis") and
                       positions.get(pid, {}).get("account_id") != aid):
        return "unmapped", "No unique account and security mapping"
    if measure != "units" and obs["currency"] != account["currency"]:
        return "currency", "Currencies differ"
    if obs["value"] is None:
        return "missing", "No reference value"
    if measure not in ("cash", "units", "basis"):
        return "context", "Different balance definition"
    rows = history[pid] if pid else history[aid]
    state = next((r for r in reversed(rows) if r['date'] <= obs["date"]), {})
    field = {"cash": "amount", "units": "units", "basis": "cost_basis"}[measure]
    value = obs["calculated"] = state.get(field)
    if value is None:
        return "missing", "No reliable recorded history"
    reference = Decimal(obs["value"])
    actual = Decimal(value)
    obs["delta"] = decimal_text(actual - reference)
    if state.get("uncertain"):
        return "ambiguous", "Check lot history and unit movements"
    if obs["source"] == "institution":
        if not reference:
            return "ambiguous", "Institution zero may be a default"
        if measure == "cash" and state["posting_gaps"]:
            return "ambiguous", "Entered and posted activity differ or posting dates are missing"
    if actual == reference:
        return "exact", None
    if obs["places"] is not None:
        step = Decimal(1).scaleb(-obs["places"])
        if actual.quantize(step, rounding=ROUND_HALF_EVEN) == reference:
            return "precision", "Matches at declared precision only"
    return "difference", "Calculated minus reference"


def compare(data, observations):
    accounts = {r["id"]: r for r in records(data, "accounts")}
    positions = {r["id"]: r for r in records(data, "positions")}
    balances, holdings = defaultdict(list), defaultdict(list)
    for r in records(data, "cash_history"):
        balances[r["account_id"]].append(r)
    for r in records(data, "position_history"):
        holdings[r["position_id"]].append(r)
    groups = defaultdict(list)
    results = []
    with localcontext(prec=660):
        for item in observations:
            obs = dict(item)
            history = holdings if obs["position_id"] else balances
            obs["status"], obs["reason"] = _compare(obs, accounts, positions, history)
            if obs["status"] in ("exact", "precision", "difference"):
                groups[tuple(obs[k] for k in FIELDS.split()[:5])].append(obs)
            results.append(obs)
        for group in groups.values():
            if len({r["value"] for r in group}) > 1 and any(r["status"] == "difference" for r in group):
                for obs in group:
                    obs.update(status="conflict", reason="Inconsistent references at this cutoff")
    data["observations"] = table(RESULTS, ([r.get(k) for k in RESULTS.split()] for r in results))
    return data
