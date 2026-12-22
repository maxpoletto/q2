"""Calculate dated register and investment history once for the CLI and browser."""

from collections import defaultdict
from datetime import date
from decimal import Decimal, localcontext
from itertools import groupby


def records(data, name):
    table = data[name]
    for row in table["rows"]:
        yield dict(zip(table["columns"], row, strict=True))


def table(columns, rows=()):
    return {"columns": columns.split(), "rows": list(rows)}


def decimal_text(value):
    if value is None:
        return None
    if value == 0:
        return "0"
    result = format(value, "f")
    return result.rstrip("0").rstrip(".") if "." in result else result


def _cash(register, issue):
    # A posting gap is a movement present on one timeline but not the other.
    # Posting metadata never moves the principal amount to another day.
    events = defaultdict(list)
    for t in register:
        day, posted = t["entered_date"], t["posted_date"]
        account, amount = t["account_id"], t["amount"]
        events[account].append((day or "", True, amount, 0))
        if day and posted != day:
            events[account].append((min(day, posted or day), False, None, 1))
            if posted:
                events[account].append((max(day, posted), False, None, -1))
        if not day or amount is None:
            issue(day, "missing_date" if not day else "missing_amount", account, t["id"])
        if t["placeholder_account_id"] or t["placeholder_target_date"]:
            issue(day, "placeholder", account, t["id"], t["position_id"])

    for account, changes in events.items():
        total, count, gaps, incomplete = Decimal(0), 0, 0, False
        changes.sort(key=lambda change: change[0])
        for day, group in groupby(changes, key=lambda change: change[0]):
            for _, movement, amount, delta in group:
                gaps += delta
                if movement:
                    count += 1
                    if amount is None or not day:
                        incomplete = True
                    else:
                        total += Decimal(amount)
            yield [account, day, None if incomplete or not count else decimal_text(total), gaps, count]


def build_history(data):
    register = list(records(data, "register"))
    findings = table("date code account_id transaction_id position_id lot_id")

    def issue(day, code, account, transaction=None, position=None, lot=None):
        findings["rows"].append([day or "", code, account, transaction, position, lot])

    with localcontext(prec=660):
        data["cash_history"] = table("account_id date amount posting_gaps count",
                                     _cash(register, issue))
    data["findings"] = findings
    return data


def cutoff(value):
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD")
    return value


def latest(data, name, key, day):
    return {r[key]: r for r in records(data, name) if r["date"] <= day}


def as_of(data, day=None):
    if day is None:
        day = max((r["entered_date"] or "" for r in records(data, "register")), default="")
    else:
        day = cutoff(day)
    balances = latest(data, "cash_history", "account_id", day)
    cash = []
    for account in records(data, "accounts"):
        cash.append({"account_id": account["id"], "currency": account["currency"],
                     "amount": None, "posting_gaps": 0, "count": 0,
                     **balances.get(account["id"], {})})
    return {"date": day, "cash": cash,
            "findings": [f for f in records(data, "findings") if f["date"] <= day]}
