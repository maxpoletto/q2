"""Calculate dated register and investment history once for the CLI and browser."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, Inexact, localcontext
from itertools import groupby

from .splits import Calendar, source_order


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


@dataclass(slots=True)
class Posting:
    """Private intermediate state for pricing the register in transaction order."""
    account: str
    day: str
    order: tuple
    cash: str | None
    fallback: bool
    position: dict | None = None


def _cash(register, issue, postings):
    # A posting gap is a movement present on one timeline but not the other.
    # Posting metadata never moves the principal amount to another day.
    events = defaultdict(list)
    for t in register:
        day, posted = t["entered_date"], t["posted_date"]
        account, amount = t["account_id"], t["amount"]
        events[account].append((day or "", t, 0))
        if day and posted != day:
            events[account].append((min(day, posted or day), None, 1))
            if posted:
                events[account].append((max(day, posted), None, -1))
        if not day or amount is None:
            issue(day, "missing_date" if not day else "missing_amount", account, t["id"])
        if t["placeholder_account_id"] or t["placeholder_target_date"]:
            issue(day, "placeholder", account, t["id"], t["position_id"])

    for account, changes in events.items():
        total, count, gaps, incomplete = Decimal(0), 0, 0, False
        changes.sort(key=lambda change: (change[0],source_order(change[1]) if change[1] else ()))
        for day, group in groupby(changes, key=lambda change: change[0]):
            movements = []
            for _, t, delta in group:
                gaps += delta
                if t:
                    movements.append(t)
            orders = Counter(t['order_id'] for t in movements)
            for t in movements:
                count += 1
                if t['amount'] is None or not day:
                    incomplete = True
                else:
                    total += Decimal(t['amount'])
                fallback = len(movements)>1 and (None in orders or orders[t['order_id']]>1)
                postings[t['id']] = Posting(account,day,source_order(t),
                                             None if incomplete else decimal_text(total),fallback)
            yield [account, day, None if incomplete or not count else decimal_text(total), gaps, count]


def build_history(data, postings):
    register = list(records(data, "register"))
    findings = table("date code account_id transaction_id position_id lot_id")

    def issue(day, code, account, transaction=None, position=None, lot=None):
        findings["rows"].append([day or "", code, account, transaction, position, lot])

    with localcontext(prec=660):
        data["cash_history"] = table("account_id date amount posting_gaps count",
                                     _cash(register, issue, postings))
        _holdings(data, register, issue, postings)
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
            "holdings": list(latest(data, "position_history", "position_id", day).values()),
            "lots": list(latest(data, "lot_history", "lot_id", day).values()),
            "observations": [o for o in records(data, "observations") if o["date"] == day],
            "findings": [f for f in records(data, "findings") if f["date"] <= day]}


def _pair(row, prefix):
    return tuple(Decimal(row[key]) if row[key] is not None else None
                 for key in (prefix + "_units", prefix + "_cost_basis"))


def _totals(states):
    def total(values):
        return None if None in values else sum(values, Decimal(0))
    if not states:
        return None, None
    return tuple(total(values) for values in zip(*states.values()))


def _movement(previous, transaction, flag):
    """Independent register-unit check. Price metadata never moves shares."""
    if previous is None:
        return None
    if transaction['investment_code'] == 23:
        num = Decimal(transaction['numerator'] or 0)
        den = Decimal(transaction['denominator'] or 0)
        with localcontext() as ctx:
            ctx.clear_flags()
            if num > 0 and den > 0:
                result = previous * num / den
                if not ctx.flags[Inexact]:
                    return result
        flag('split_review', transaction['id'])
        return None
    if not transaction['investment_action'] or transaction['units'] is None:
        flag('uncertain_units', transaction['id'])
        return None
    return previous + Decimal(transaction['units'])


def _holdings(data, register, issue, postings):
    positions = {p['id']: p for p in records(data, 'positions')}
    lots = {lot['id']: lot for lot in records(data, 'lots')}
    transactions = {t['id']: t for t in register}
    # Dated events are keyed by the position, day and parent transaction.
    # Boundary checks deliberately run on their own day, never at earlier cutoffs.
    events = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    boundaries = defaultdict(list)
    broken_changes = defaultdict(list)
    for t in register:
        if not t['investment']:
            continue
        pid, day = t['position_id'], t['entered_date']
        if not t['investment_action']:
            issue(day, 'unknown_action', t['account_id'], t['id'], pid)
        if pid not in positions:
            issue(day, 'missing_position', t['account_id'], t['id'], pid)
        else:
            events[pid][day or ''][t['id']] = []
    for lot in lots.values():
        pid = lot['position_id']
        if pid not in positions:
            issue(None, 'missing_position', None, position=pid, lot=lot['id'])
            continue
        for boundary in ('initial', 'latest'):
            day = lot[boundary + '_date']
            if day:
                events[pid][day]
                boundaries[pid, day].append((lot, boundary))
    for change in records(data, 'changes'):
        lot = lots.get(change['lot_id'])
        if lot and lot['position_id'] in positions:
            pid = lot['position_id']
            events[pid][change['transaction_date'] or ''][change['transaction_id']].append(change)
        else:
            tid = change['transaction_id']
            t = transactions.get(tid, {})
            pid, day = t.get('position_id'), change['transaction_date']
            if pid in positions:
                events[pid][day or '']
                broken_changes[pid, day or ''].append((tid, change['lot_id']))
            else:
                issue(day, 'change_link', t.get('account_id'), tid, pid, change['lot_id'])
    splits = Calendar(records(data, 'security_splits'),register,positions)

    data['position_history'] = table('position_id account_id date units cost_basis register_units uncertain')
    data['lot_history'] = table('lot_id position_id date units cost_basis')
    for pid, days in events.items():
        position = positions[pid]
        account = position['account_id']
        security_splits = splits.events[position['security_id']].keys()
        states = {}
        register_units = Decimal(0)
        divergent = False
        uncertain = False

        def flag(code, tid=None, lid=None):
            nonlocal uncertain
            uncertain = True
            issue(day, code, account, tid, pid, lid)

        def order(tid):
            return int(transactions.get(tid, {}).get('order_id') or 0)

        for day in sorted(days.keys() | security_splits):
            units, _ = _totals(states)
            if day not in days and not units:
                continue
            groups = days[day]
            if day in security_splits and units and (pid,day) not in splits.matches:
                flag('split_review')
            if not day:
                flag('missing_date')
            for tid, lid in broken_changes[pid, day]:
                flag('change_link', tid, lid)
            if len(set(map(order, groups))) < len(groups):
                flag('ambiguous_order')
            touched = defaultdict(list)
            for tid in sorted(groups, key=lambda k: postings[k].order if k in postings else ()):
                changes = groups[tid]
                t = transactions.get(tid)
                matched = (t and t['position_id']==pid and t['entered_date']==day
                           and t['account_id']==account)
                if not matched:
                    flag('change_link', tid)
                else:
                    register_units = _movement(register_units, t, flag)
                expected = set()
                for c in changes:
                    lid = c['lot_id']
                    before, after = _pair(c, 'before'), _pair(c, 'after')
                    if lid in states:
                        if states[lid] != before:
                            flag('discontinuity', tid, lid)
                    else:
                        if not lots[lid]['initial_date']:
                            flag('missing_date', tid, lid)
                        if any(v not in (0, None) for v in before):
                            flag('discontinuity', tid, lid)
                    if None in after:
                        flag('incomplete_lot', tid, lid)
                    states[lid] = after
                    touched[lid].append(after)
                    expected.add(_pair(c, 'after_position'))
                totals = _totals(states)
                # Link divergence to the movement that caused it, rather
                # than repeating the same difference on every later date.
                if not states and register_units:
                    flag('incomplete_lot', tid)
                differs = (register_units is not None and totals[0] is not None
                           and register_units != totals[0])
                if differs and not divergent:
                    flag('unit_mismatch', tid)
                divergent = differs
                if any(v is not None and v != totals[i] for pair in expected
                       for i, v in enumerate(pair)):
                    flag('position_mismatch', tid)
                if matched:
                    postings[tid].position = dict(position_id=pid, units=decimal_text(totals[0]),
                        register_units=decimal_text(register_units), uncertain=uncertain)
            for lot, boundary in boundaries[pid, day]:
                lid = lot['id']
                snapshots = touched[lid]
                index = 0 if boundary == 'initial' else -1
                if not snapshots or snapshots[index] != _pair(lot, boundary):
                    flag('opening_mismatch' if boundary == 'initial' else 'latest_mismatch', lid=lid)
                    if not snapshots:
                        states[lid] = (None, None)
            for lid in touched:
                data['lot_history']['rows'].append([lid, pid, day, *map(decimal_text, states[lid])])
            units, basis = _totals(states)
            data['position_history']['rows'].append(
                [pid, account, day, decimal_text(units), decimal_text(basis),
                 decimal_text(register_units), uncertain])
