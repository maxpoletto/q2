"""Dated, quantity-independent quotes and exact account values."""

from bisect import bisect_right
from collections import Counter, defaultdict
from copy import copy
from datetime import date
from fractions import Fraction
from itertools import groupby
import re

from . import eod, history, reconcile
from .quicken import decimal_value
from .splits import Calendar
from .fixed import decimal


def ratio(number):
    return [str(number.numerator), str(number.denominator)]


def currency(code):
    return isinstance(code, str) and re.fullmatch('[A-Z]{3}', code)


def old(day, cutoff):
    return (date.fromisoformat(cutoff) - date.fromisoformat(day)).days > 7


def fx_on(rows, base, target):
    """One publication day. Prefer direct quotes, then an unambiguous bridge."""
    pairs = {}
    for _, left, right, text, source in rows:
        if not currency(left) or not currency(right) or left == right:
            continue
        rate = Fraction(text)
        priority = {'Manual': 3, 'ECB': 2, 'Quicken': 1}[source]
        for a,b,value in ((left,right,rate),(right,left,1/rate)):
            previous = pairs.get((a,b))
            if not previous or previous[0] < priority:
                pairs[a,b] = priority,value,source
            elif previous[0] == priority and previous[1] != value:
                pairs[a,b] = priority,None,'Conflict'
    if (base,target) in pairs:
        return pairs[base,target][1:]
    result = None
    for (left,bridge), (_,a,first) in pairs.items():
        if base == left and (bridge,target) in pairs:
            _,b,second = pairs[bridge,target]
            if not a or not b or (result and result[0] != a*b):
                return None,'Conflict'
            result = a*b, first if first == second else first+' / '+second
    return result


def exchange(rows, base, target, start, end, *, latest=False):
    by_day = defaultdict(list)
    for row in rows:
        if start <= row[0] <= end:
            by_day[row[0]].append(row)
    for day in sorted(by_day, reverse=latest):
        result = fx_on(by_day[day],base,target)
        if result:
            yield day,*result


def resolve_prices(rows, alternatives):
    for day,group in groupby(rows, key=lambda row: row[0]):
        observations = list(group)
        _,text,source = observations[0]
        if len(observations)>1:
            alternatives[day] = [list(r[1:]) for r in observations]
        if source!='Manual' and any(Fraction(row[1]) != Fraction(text) for row in observations[1:]):
            text,source = None,'Conflict'
        yield [day,text,source]


class Market:
    """Only keep the ledger projections needed for on-demand valuation."""
    store = db = None

    def __init__(self, db, data, postings):
        self.postings = postings
        self.ledger = {key:data[key] for key in ('cash_history','position_history')}
        self.accounts = {r['id']:r['currency'] for r in reconcile.records(data,'accounts')}
        self.positions = {r['id']:r for r in reconcile.records(data,'positions')}
        self.splits = Calendar(reconcile.records(data,'security_splits'),
                               reconcile.records(data,'register'),self.positions)
        self.first = {}
        for row in reconcile.records(data,'register'):
            key,day = row['account_id'],row['entered_date']
            if day:
                self.first[key] = min(day,self.first.get(key,day))
        self.start = min(self.first.values(),default=None)
        self.missing = [f for f in reconcile.records(data,'findings') if f['code']=='missing_position']
        self.evidence = [o for o in reconcile.records(data,'observations')
                         if o['status'] in ('difference','conflict') and o['measure'] in ('units','cash')]
        self.quotes = data['quotes']['rows']
        self.rates = []
        self.securities = {}
        self.prices = defaultdict(list)
        native = any(r[1]=='close_scale' for r in db.execute('PRAGMA table_info(prices)'))
        size = 'quantity(shares_per_contract)' if native else 'shares_per_contract'
        for key,name,ticker,code,multiple,strike,maturity in db.execute(f"""
                SELECT id,name,ticker,currency,{size},strike_price,maturity_date FROM securities"""):
            self.securities[str(key)] = dict(name=name, ticker=ticker, currency=code,
                unsupported=decimal_value(multiple or 0) not in (0,1) or bool(strike or maturity))
        symbols = Counter(s['ticker'] for s in self.securities.values())
        for key,isin in db.execute("""
                SELECT security_id,min(identifier) FROM security_ids WHERE upper(type)='ISIN'
                AND security_id IN (SELECT id FROM securities)
                GROUP BY security_id HAVING count(DISTINCT identifier)=1"""):
            self.securities[str(key)]['isin'] = isin
        for info in self.securities.values():
            info['ambiguous'] = bool(info['ticker'] and symbols[info['ticker']] > 1)
        close = 'unpack(close,close_scale)' if native else 'close'
        for key,day,price,source in db.execute(f"""
                SELECT security_id,quote_date,{close},source FROM prices
                WHERE quote_date IS NOT NULL AND close>0 ORDER BY security_id,quote_date,id"""):
            try:
                reconcile.cutoff(day)
            except (TypeError,ValueError):
                continue
            self.prices[str(key)].append((day,format(decimal_value(price),'f'),
                                          'Quicken' + (' · '+source if source else '')))

    def query(self, action, **args):
        if not self.store:
            return self._query(action,args)
        with history.connect(*self.store) as db:
            request = copy(self)
            request.db = db
            request.listings = eod.listings(db)
            if action in ('fx','balances','register','rates'):
                end = args.get('day',args.get('end',date.today().isoformat()))
                start = end if action=='rates' else args.get('start','0001-01-01')
                if not isinstance(end,str) or not isinstance(start,str):
                    raise ValueError('Expected dates')
                codes = None
                if action=='fx':
                    codes = [args.get('base'),args.get('target')]
                    codes.extend(c for row in self.quotes+self.rates for c in row[1:3])
                cached = list(history.rates(db,start,end,latest=action in ('balances','register'),codes=codes,
                                            related=self.quotes+self.rates))
                request.rates = self.merged_rates(cached)
            if action in ('catalog','prices'):
                request.securities = {k:dict(s) for k,s in self.securities.items()}
                symbols = Counter()
                for key,name,ticker,code in db.execute('SELECT id,name,ticker,currency FROM securities'):
                    request.securities.setdefault(str(key),dict(name=name,ticker=ticker,currency=code))
                    symbols[ticker] += 1
                for s in request.securities.values():
                    s['ambiguous'] = bool(s['ticker'] and symbols[s['ticker']]>1)
            return request._query(action,args)

    def merged_rates(self, cached):
        known = {(r[0],r[2]) for r in cached}
        return [r for r in self.rates if (r[0],r[2]) not in known]+cached

    def _query(self, action, args):
        if not all(isinstance(v,str) for v in args.values()):
            raise ValueError('Expected text')
        if action == 'catalog' and not args:
            securities = {k:dict(s) for k,s in self.securities.items()}
            for key,security in securities.items():
                points = self.prices.get(key)
                security.update(oldest=points[0][0] if points else None,newest=points[-1][0] if points else None)
            codes = set(self.accounts.values()) | {s['currency'] for s in self.securities.values()}
            if self.db:
                for key,first,last in self.db.execute("""
                        SELECT security_id,
                           (SELECT min(day) FROM market_points WHERE series_id=s.id),
                           (SELECT max(day) FROM market_points WHERE series_id=s.id)
                        FROM market_series s WHERE provider='Manual' OR EXISTS (
                            SELECT 1 FROM security_ids i
                            WHERE i.security_id=s.security_id AND i.type='EODHD:'||s.id)
                    """):
                    if first:
                        item = securities[str(key)]
                        item['oldest'] = min(item['oldest'] or '9999-12-31',history.iso(first))
                        item['newest'] = max(item['newest'] or '',history.iso(last))
                codes.add('EUR')
                codes.update(r[0] for r in self.db.execute(
                    "SELECT currency FROM market_series WHERE provider='ECB'"))
            codes.update(code for row in self.quotes+self.rates for code in row[1:3])
            return dict(start=self.start, securities=securities,
                        currencies=sorted(c for c in codes if currency(c)))
        if action in ('balances','register') and set(args)=={'day'}:
            result = self.balances(reconcile.cutoff(args['day']))
            if action == 'register':
                from .account_history import running
                result['running'] = running(self)
            return result
        if action == 'rates' and set(args)=={'day'}:
            day = reconcile.cutoff(args['day'])
            return dict(rows=[r for r in self.rates if r[0]==day])
        start = reconcile.cutoff(args.pop('start','0001-01-01'))
        end = reconcile.cutoff(args.pop('end',date.today().isoformat()))
        if start > end:
            raise ValueError('Reversed interval')
        if action == 'history' and set(args) in ({'account'},{'account','target'}):
            from .account_history import daily
            key = args['account']
            target = args.get('target',self.accounts.get(key))
            if (key in self.accounts and end <= date.today().isoformat() and
                    (target == self.accounts[key] or currency(target) and target in self.accounts.values())):
                return daily(self,key,target,start,end)
        if action == 'prices' and set(args)=={'security'} and args['security'] in self.securities:
            alternatives = {}
            points = list(self.series(args['security'],start,end,alternatives=alternatives))
            return dict(points=points,alternatives=alternatives,
                        **self.splits.chart(args['security'],points,end))
        if action == 'fx' and set(args)=={'base','target'}:
            base,target = args['base'],args['target']
            if currency(base) and currency(target) and base != target:
                rows = exchange(self.quotes+self.rates,base,target,start,end)
                return dict(points=[[day,decimal(v) if v else None,src] for day,v,src in rows])
        raise ValueError('Unknown market query')

    def series(self, key, start, end, latest=False, alternatives=None):
        rows = self.prices.get(key,[])
        limit = bisect_right(rows,end,key=lambda r:r[0])
        lower = max(start,rows[limit-1][0]) if latest and limit else start
        first = bisect_right(rows,(lower,),hi=limit)
        extra = list(history.prices(self.db,key,start,end,latest)) if self.db else []
        combined = sorted(extra+rows[first:limit],key=lambda r:r[0],reverse=latest)
        return resolve_prices(combined,alternatives if alternatives is not None else {})

    def close(self, key, day):
        return next(self.series(key,'0001-01-01',day,True),None)

    def fx(self, base, target, day):
        return next(exchange(self.quotes+self.rates,base,target,'',day,latest=True),None)

    def holding(self, row, code, day, quotes, through):
        pid = row['position_id']
        pos = self.positions[pid]
        key = pos['security_id']
        security = self.securities.get(key,{})
        local = security.get('currency')
        item = dict(position=pid,security=key,name=pos['name'],ticker=pos['ticker'],
                    currency=local,units=row['units'],register=row['register_units'],issues=[])
        issues = item['issues']
        if row['uncertain'] or row['units'] is None or row['register_units'] != row['units']:
            issues.append('Review units')
        if security.get('unsupported'):
            issues.append('Review price multiplier')
        listings = [r for r in self.listings if str(r['security_id'])==key] if self.db else []
        if listings and not any((r['first_day'] or 1)<=history.ordinal(day)<=
                                (r['last_day'] or 3652059) for r in listings):
            issues.append('Outside listing dates')
        if not currency(local):
            issues.append('Unknown listing currency')
        price = quotes.close(key,day)
        if not price:
            issues.append('Missing close')
        else:
            when,text,source = price
            item.update(price_day=when,price=text,source=source,stale=old(when,day))
            factor = self.splits.factor(key,pid,when,day,through)
            if not text:
                issues.append('Conflicting closes')
            elif not factor:
                issues.append('Review split and close')
            elif factor!=1:
                item.update(raw_price=text,price=decimal(Fraction(text)/factor))
        if issues:
            return item,None
        value = Fraction(row['units'])*Fraction(text)/factor
        item['local'] = ratio(value)
        if code != local:
            fx = quotes.fx(local,code,day)
            if not fx or not fx[1]:
                issues.append('Conflicting FX' if fx else 'Missing FX')
                return item,None
            when,rate,source = fx
            item.update(fx=decimal(rate),fx_day=when,fx_source=source,stale=item['stale'] or old(when,day))
            value *= rate
        item['value'] = ratio(value)
        return item,value

    def checks(self):
        """Missing links persist. Conflicting references affect just their own day."""
        missing, evidence = {}, defaultdict(set)
        for row in self.missing:
            key,day = row['account_id'],row['date']
            missing[key] = min(day,missing.get(key,day))
        for row in self.evidence:
            evidence[row['account_id']].add(row['date'])
        return missing,evidence

    @staticmethod
    def active(row):
        return row['uncertain'] or row['register_units']!='0' or row['units'] not in (None,'0')

    def balance(self, key, day, amount, holdings, checks, quotes, through=None):
        code = self.accounts.get(key)
        issues = []
        if amount is None:
            issues.append('Unknown cash')
        if not currency(code):
            issues.append('Unknown currency')
        missing,evidence = checks
        if key in missing and missing[key]<=day:
            issues.append('Missing position')
        if day in evidence[key]:
            issues.append('Check reference')
        account = dict(currency=code,cash=amount,positions=[],issues=issues,stale=False)
        total = Fraction()
        for row in holdings:
            item,value = self.holding(row,code,day,quotes,through)
            account['positions'].append(item)
            if item.get('stale'):
                account['stale'] = True
            if value is not None:
                total += value
            elif 'Unpriced holdings' not in issues:
                issues.append('Unpriced holdings')
        account['holdings'] = ratio(total)
        value = None if issues else total+Fraction(amount)
        account['value'] = None if value is None else ratio(value)
        return account,value

    def balances(self, day):
        cash = reconcile.latest(self.ledger,'cash_history','account_id',day)
        holdings = reconcile.latest(self.ledger,'position_history','position_id',day)
        groups = defaultdict(list)
        for row in holdings.values():
            if self.active(row):
                groups[row['account_id']].append(row)
        checks = self.checks()
        accounts = {}
        for key in self.accounts:
            amount = cash.get(key,{}).get('amount')
            accounts[key],_ = self.balance(key,day,amount,groups[key],checks,self)
        return dict(day=day,accounts=accounts)
