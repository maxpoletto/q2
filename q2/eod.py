"""Explicitly mapped EODHD listings. Keep provider credentials server-side."""

from decimal import Decimal
from http.client import HTTPException
import json
import os
import re
from secrets import token_hex
import sqlite3
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, build_opener

from . import fixed, history


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


open_url = build_opener(NoRedirect).open
SYMBOL = re.compile(r'[A-Z0-9][A-Z0-9_-]{0,29}\.[A-Z0-9]{1,10}')
ISIN = re.compile(r'[A-Z]{2}[A-Z0-9]{9}[0-9]')
LIMIT = 8 * 1024 * 1024


def configured():
    return bool(os.environ.get('Q2_EODHD_TOKEN'))


def edit(db, action, fields):
    from .edits import identifier
    if action=='feed' and set(fields)=={'series','command'}:
        command = fields['command']
        if command not in ('pause','resume','refresh','detach'):
            raise ValueError('Invalid command')
        enabled = int(command not in ('pause','detach'))
        key = identifier(fields['series'])
        if not db.execute("""
            UPDATE market_series SET enabled=?,retry_at=0,lease=NULL,lease_until=NULL
            WHERE id=? AND provider='EODHD' AND (?=0 OR enabled=0 OR lease IS NULL)
        """,(enabled,key,enabled)).rowcount:
            raise ValueError('No available series')
        if command=='detach':
            db.execute("UPDATE security_ids SET type='Detached:'||type WHERE type=?",('EODHD:'+str(key),))
        return
    if (action!='listing' or set(fields)!={'security','symbol','isin','unit','first','last'}
            or not all(isinstance(v,str) for v in fields.values())):
        raise ValueError('Invalid listing fields')
    key = identifier(fields['security'])
    symbol,isin,unit = fields['symbol'],fields['isin'],fields['unit']
    row = db.execute('SELECT currency FROM securities WHERE id=?',(key,)).fetchone()
    if not row or not SYMBOL.fullmatch(symbol) or not ISIN.fullmatch(isin):
        raise ValueError('Invalid symbol, ISIN or security')
    code = row[0]
    if not re.fullmatch('[A-Z]{3}',code or '') or (unit!=code and (unit,code)!=('GBX','GBP')):
        raise ValueError('Unexpected price unit')
    first,last = (history.ordinal(fields[k]) if fields[k] else None for k in ('first','last'))
    if first and last and first>last:
        raise ValueError('Reversed listing dates')
    if db.execute("""
            SELECT 1 FROM market_series s WHERE provider='EODHD' AND security_id=?
            AND EXISTS (SELECT 1 FROM security_ids i WHERE i.security_id=s.security_id AND i.type='EODHD:'||s.id)
            AND coalesce(first_day,1)<=? AND coalesce(last_day,3652059)>=?
        """,(key,last or 3652059,first or 1)).fetchone():
        raise ValueError('Overlapping symbol dates')
    if db.execute("""SELECT 1 FROM security_ids WHERE security_id=? AND upper(type)='ISIN'
                     AND upper(identifier)<>?""",(key,isin)).fetchone():
        raise ValueError('Different imported ISIN')
    cursor = db.execute("""
        INSERT INTO market_series(provider,security_id,currency,symbol,first_day,last_day,divisor,enabled,retry_at)
        VALUES('EODHD',?,?,?,?,?,?,1,0)
    """,(key,code,symbol,first,last,100 if unit!=code else 1))
    db.execute('INSERT INTO security_ids(security_id,type,identifier) VALUES (?,?,?)',
               (key,'EODHD:'+str(cursor.lastrowid),isin))


def listings(db):
    return [dict(row) for row in db.execute("""
        SELECT s.*,i.identifier isin,
               (SELECT max(day) FROM market_points WHERE series_id=s.id) newest
        FROM market_series s
        JOIN security_ids i ON i.security_id=s.security_id AND i.type='EODHD:'||s.id
        JOIN securities a ON a.id=s.security_id AND a.currency=s.currency
        WHERE s.provider='EODHD' ORDER BY s.id
    """)]


def window(row,start,now):
    # Use completed UTC days, including the preceding Friday on weekends.
    end = now.date().toordinal()-1
    end -= max(0,(end-1)%7-4)
    lower = max(start or row['first_day'] or end-365,row['first_day'] or 1)
    return lower, min(end,row['last_day'] or end)


def summary(rows,start,now):
    return [dict(id=str(r['id']),security=str(r['security_id']),symbol=r['symbol'],isin=r['isin'],
                 first=history.iso(r['first_day']),last=history.iso(r['last_day']),
                 unit='GBX' if r['divisor']==100 else r['currency'],enabled=bool(r['enabled']),
                 failures=r['failures'],busy=(r['lease_until'] or 0)>now.timestamp(),
                 pending=r['retry_at']==0 and lower<=upper,
                 success=r['last_success'],checked=history.iso(r['checked_to']),gap=history.iso(r['gap']),
                 newest=history.iso(r['newest']))
            for r in rows for lower,upper in [window(r,start,now)]]


def request(endpoint,**args):
    params = urlencode(dict(api_token=os.environ['Q2_EODHD_TOKEN'],fmt='json',**args))
    with open_url('https://eodhd.com/api/'+endpoint+'?'+params,timeout=12) as response:
        body = response.read(LIMIT+1)
    if len(body)>LIMIT:
        raise ValueError('Oversized provider response')
    items = json.loads(body,parse_float=Decimal)
    if not isinstance(items,list) or not items or any(not isinstance(item,dict) for item in items):
        raise ValueError('Expected a nonempty provider table')
    return items


def fetch(series,start,end):
    symbol = series['symbol']
    if not SYMBOL.fullmatch(symbol) or not ISIN.fullmatch(series['isin']):
        raise ValueError('Invalid listing')
    ticker,exchange = symbol.split('.')
    matches = request('search/'+ticker,exchange=exchange)
    match, = [r for r in matches if r.get('Code')==ticker and r.get('Exchange')==exchange]
    unit = 'GBX' if series['divisor']==100 else series['currency']
    if (match.get('Currency')!=unit or match.get('ISIN')!=series['isin'] or
            match.get('Type') not in ('Common Stock','ETF','Fund','Mutual Fund')):
        raise ValueError('Check listing identity and denomination')
    data = request('eod/'+symbol,period='d',order='a',
                   **{'from':history.iso(start),'to':history.iso(end)})
    result = []
    for item in data:
        day = history.ordinal(item['date'])
        value,scale = fixed.coefficient(item['close'])
        if not value or value<0 or not start<=day<=end or (result and result[-1][1]>=day):
            raise ValueError('Invalid close or date')
        result.append((series['id'],day,value,scale))
    return result


def run(store, start, opening, now, stopped):
    if not configured():
        return
    with history.connect(*store) as db:
        rows = listings(db)
    stamp = int(now.timestamp())
    for row in rows:
        if stopped.is_set():
            return
        lower,upper = window(row,start,now)
        if (not row['enabled'] or lower>upper or (row['retry_at'] or 0)>stamp or
                (row['retry_at']!=0 and (row['checked_to'] or 0)>=upper)):
            continue
        first = max(lower,(row['gap'] or row['checked_to'] or lower)-7)
        if first==start and row['security_id'] in opening:
            first = max(1,first-7,row['first_day'] or 1)
        key,lease = row['id'],token_hex(16)
        with history.connect(*store,write=True) as db:
            if not db.execute("""
                UPDATE market_series SET lease=?,lease_until=? WHERE id=? AND enabled
                AND coalesce(lease_until,0)<=? AND checked_to IS ? AND retry_at IS ?
            """,(lease,stamp+180,key,stamp,row['checked_to'],row['retry_at'])).rowcount:
                continue
        try:
            points = fetch(row,first,upper)
            before = [p for p in points if p[1]<lower]
            points = before[-1:] + [p for p in points if p[1]>=lower]
            previous = lower if first<lower else first
            gap = None
            for _,day,_,_ in points:
                if day-previous>7:
                    gap = max(lower,previous if day==points[0][1] else previous+1)
                    break
                previous = day
            if not gap and upper-previous>7:
                gap = previous+1
            with history.connect(*store,write=True) as db:
                if not db.execute("""
                    UPDATE market_series SET checked_from=?,checked_to=?,gap=?,last_success=?,
                        failures=0,retry_at=NULL,lease=NULL,lease_until=NULL WHERE id=? AND lease=?
                """,(lower,upper,gap,now.isoformat(),key,lease)).rowcount:
                    continue
                db.executemany(history.MERGE,points)
        except (HTTPException,OSError,ValueError,KeyError,TypeError,RecursionError,sqlite3.Error) as exc:
            limited = getattr(exc,'code',None) in (401,402,403,429)
            delay = 86400 if limited else min(21600,900*2**min(row['failures'],5))
            with history.connect(*store,write=True) as db:
                db.execute("""UPDATE market_series SET failures=failures+1,retry_at=?,lease=NULL,
                              lease_until=NULL WHERE id=? AND lease=?""",(stamp+delay,key,lease))
                if limited:
                    db.execute("""UPDATE market_series SET retry_at=? WHERE enabled AND provider='EODHD'
                                  AND lease IS NULL""",(stamp+delay,))
                    return
