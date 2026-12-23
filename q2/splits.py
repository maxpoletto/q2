"""Match posted changes in units to the date prices start trading ex-split."""

from collections import defaultdict
from datetime import date
from fractions import Fraction

from .fixed import decimal


def source_order(row):
    """Same-day SQLite order, including NULL first and a numeric ID tie-break."""
    order = row['order_id']
    return order is not None, int(order or 0), int(row['id'])


def ratio(row):
    n = Fraction(row['numerator'] or 0)
    d = Fraction(row['denominator'] or 0)
    return n/d if n>0 and d>0 else None


def adjacent(entered, effective):
    if entered == effective:
        return True
    day = date.fromisoformat(entered)
    distance = (date.fromisoformat(effective)-day).days
    return distance == 1 or (day.weekday()==4 and distance==3)


class Calendar:
    def __init__(self, metadata, transactions, positions):
        self.events = defaultdict(dict)
        for row in metadata:
            day, factor = row['split_date'], ratio(row)
            if not day or factor==1:
                continue
            events = self.events[row['security_id']]
            if events.setdefault(day,factor)!=factor:
                events[day] = None

        self.matches = {}
        self.unmatched = defaultdict(set)
        candidates = defaultdict(list)
        for t in transactions:
            if t['investment_code']!=23 or not t['entered_date']:
                continue
            pid,day = t['position_id'],t['entered_date']
            posting = day,source_order(t)
            events = self.events.get(positions.get(pid,{}).get('security_id'),{})
            possible = [ex for ex in events if adjacent(day,ex)]
            if len(possible)==1 and events[possible[0]] and events[possible[0]]==ratio(t):
                candidates[pid,possible[0]].append(posting)
            else:
                self.unmatched[pid].add(posting)
        for key,days in candidates.items():
            if len(days)==1:
                self.matches[key] = days[0]
            else:
                self.unmatched[key[0]].update(days)

    def factor(self, key, pid, close, cutoff, through=None):
        """Convert a dated close to the unit basis in effect in this position."""
        def reached(posting):
            day,order = posting
            return day < cutoff or day == cutoff and (through is None or order <= through)

        if any(close <= p[0] and reached(p) for p in self.unmatched.get(pid,())):
            return None
        result = Fraction(1)
        for ex,ratio in self.events.get(key,{}).items():
            posted = self.matches.get((pid,ex))
            if not posted and close < ex <= cutoff:
                return None
            if posted and close < ex and reached(posted):
                result *= ratio
            elif posted and close >= ex and not reached(posted):
                # The day's close is ex-split but this row still has the old units.
                result /= ratio
        return result

    def chart(self,key,points,end):
        """Only rebase the display series. Keep quoted closes and lot units intact."""
        events = sorted((day,r) for day,r in self.events.get(key,{}).items()
                        if points and points[0][0] < day <= end)
        splits = [[day,str(r.numerator),str(r.denominator)] if r else [day,None,None]
                  for day,r in events]
        adjusted = []
        if events:
            factor = Fraction(1)
            for day,text,_ in reversed(points):
                while events and events[-1][0]>day:
                    _,r = events.pop()
                    factor = factor*r if factor and r else None
                if factor!=1:
                    text = decimal(Fraction(text)/factor) if text and factor else None
                adjusted.append(text)
            adjusted.reverse()
        return dict(splits=splits,adjusted=adjusted)
