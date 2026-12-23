"""Dated account values at each posting and at the end of each day."""

from collections import defaultdict

from . import history, reconcile
from .fixed import decimal
from .market import exchange, old, ratio


def cursor(rows):
    """Consume a chronological series once, carrying the last observation forward."""
    current = None
    following = next(rows,None)

    def through(day):
        nonlocal current,following
        while following and following[0] <= day:
            current,following = following,next(rows,None)
        return current

    return through


class Quotes:
    def __init__(self, market, keys, codes, start, end):
        self.closes = {}
        self.pairs = {}
        self.end = end
        self.rows = market.quotes + market.rates
        prior = history.iso(history.ordinal(start)-1)

        def prices(key):
            if prior:
                opening = market.close(key,prior)
                if opening:
                    yield opening
            yield from market.series(key,start,end)

        for key in keys:
            self.closes[key] = cursor(prices(key))
            codes.add(market.securities.get(key,{}).get('currency'))
        if market.db and len(codes)>1:
            # Include possible bridges with imported quotes. The opening rate
            # can predate both the range and either leg's latest publication.
            codes.update(c for row in self.rows for c in row[1:3])
            cached = list(history.rates(market.db,'0001-01-01',end,codes=codes))
            self.rows = market.quotes + market.merged_rates(cached)

    def close(self, key, day):
        return self.closes[key](day)

    def fx(self, base, target, day):
        if (base,target) not in self.pairs:
            self.pairs[base,target] = cursor(exchange(self.rows,base,target,'',self.end))
        return self.pairs[base,target](day)


def point(balance, value, day, target, quotes):
    positions = balance['positions']
    result = dict(day=day,value=balance['value'],issues=balance['issues'],stale=balance['stale'])
    for field in ('price_day','fx_day'):
        oldest = min((p[field] for p in positions if field in p),default=None)
        if oldest:
            result['close_day' if field=='price_day' else field] = oldest
    code = balance['currency']
    if value is not None and target != code:
        fx = quotes.fx(code,target,day)
        if not fx or not fx[1]:
            result['issues'].append('Conflicting FX' if fx else 'Missing FX')
            result['value'] = None
        else:
            when,rate,source = fx
            result.update(value=ratio(value*rate),conversion=[when,decimal(rate),source],
                          stale=result['stale'] or old(when,day))
    return result


def update_position(market, holdings, row):
    pid = row['position_id']
    if market.active(row):
        holdings[pid] = row
    else:
        holdings.pop(pid,None)


def daily(market, account, target, start, end):
    first = market.first.get(account)
    points = []
    if not first or first > end:
        return dict(first=first,points=points)
    start = max(first,start)

    # Both projections contain cumulative states in date order per account
    # or position. Fold all earlier changes into the first requested day.
    cash = {}
    for row in reconcile.records(market.ledger,'cash_history'):
        if row['account_id']==account and row['date']<=end:
            cash[max(start,row['date'])] = row['amount']
    changes = defaultdict(dict)
    for row in reconcile.records(market.ledger,'position_history'):
        if row['account_id']==account and row['date']<=end:
            changes[max(start,row['date'])][row['position_id']] = row
    keys = {market.positions[pid]['security_id'] for change in changes.values()
            for pid,row in change.items() if market.active(row)}
    quotes = Quotes(market,keys,{market.accounts[account],target},start,end)
    checks = market.checks()
    amount,holdings = None,{}
    for ordinal in range(history.ordinal(start),history.ordinal(end)+1):
        day = history.iso(ordinal)
        amount = cash.get(day,amount)
        for row in changes.get(day,{}).values():
            update_position(market,holdings,row)
        balance,value = market.balance(account,day,amount,holdings.values(),checks,quotes)
        points.append(point(balance,value,day,target,quotes))
    return dict(first=first,points=points)


def running(market):
    """Price the entire register in one chronological pass, before UI filters."""
    result = {}
    transactions = defaultdict(list)
    ends = defaultdict(list)
    for tid,post in market.postings.items():
        transactions[post.day,post.account].append((tid,post))
    for row in reconcile.records(market.ledger,'position_history'):
        ends[row['date'],row['account_id']].append(row)
    if not transactions:
        return result

    keys = {market.positions[row['position_id']]['security_id']
            for changes in ends.values() for row in changes}
    codes = {market.accounts.get(account) for _,account in ends}
    end = max(day for day,_ in transactions) or '0001-01-01'
    quotes = Quotes(market,keys,codes,'0001-01-01',end)
    checks = market.checks()
    missing = {row['transaction_id'] for row in market.missing}
    missing_so_far = {}
    interim = missing_so_far,defaultdict(set)
    positions = defaultdict(dict)
    values = {}
    for day,account in sorted(transactions.keys() | ends.keys(),key=lambda key:key[0]):
        active = positions[account]

        # A dated lot boundary or security split can occur without a posting.
        # Publish final checks and closing quantities only at the last row.
        rows = transactions.get((day,account),())
        closing = ends.get((day,account),())
        if not rows:
            for row in closing:
                update_position(market,active,row)
        for tid,post in rows:
            if tid in missing:
                missing_so_far[account] = day
            if not day:
                result[tid] = dict(cash=None,value=None,issues=['Missing date','Unknown cash'])
                continue
            last = tid == rows[-1][0]
            if last:
                for row in closing:
                    update_position(market,active,row)
            elif post.position:
                update_position(market,active,post.position)
            balance,value = market.balance(account,day,post.cash,active.values(),
                checks if last else interim,quotes,through=None if last else post.order)
            item = point(balance,value,day,balance['currency'],quotes)
            del item['day']
            item['cash'] = post.cash
            if post.fallback:
                item['fallback'] = True
            if active:
                item['holdings'] = balance['holdings']
                item['issues'].extend(dict.fromkeys(issue for position in balance['positions']
                                                    for issue in position['issues']))
            result[tid] = item
            if value is not None:
                values[tid] = value

    # SortableTable compares numbers. Give it small integer ranks instead
    # of sending rounded amounts through the floating-point comparator.
    ranks = {value:i for i,value in enumerate(sorted(set(values.values())),1)}
    for tid,value in values.items():
        result[tid]['rank'] = ranks[value]
    return result
