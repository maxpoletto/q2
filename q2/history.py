"""Local price corrections and compact, dated series in native files."""

from contextlib import closing, contextmanager
from datetime import date
import os
import re
import sqlite3

from . import fixed, native
from .quicken import BackupError
from .reconcile import cutoff


def ordinal(day):
    return date.fromisoformat(cutoff(day)).toordinal()


def iso(day):
    return date.fromordinal(day).isoformat() if day else None


@contextmanager
def connect(path, identity, uuid, *, write=False):
    if not os.path.samestat(identity,path.stat()):
        raise BackupError('Opened file was replaced')
    uri = path.as_uri() + ('?mode=rw' if write else '?mode=ro')
    with closing(sqlite3.connect(uri,uri=True,timeout=3)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        if native.check_schema(db)!=3 or db.execute('SELECT file_uuid FROM file_info').fetchone()[0]!=uuid:
            raise BackupError('File changed')
        yield db


MERGE = """
    INSERT INTO market_points VALUES (?,?,?,?)
    ON CONFLICT(series_id,day) DO UPDATE SET value=excluded.value,scale=excluded.scale
    WHERE value<>excluded.value OR scale<>excluded.scale
"""


def edit(db, action, fields):
    from .edits import identifier, label
    if action == 'watch' and set(fields)=={'name','ticker','currency'}:
        name,ticker,code = (label(fields[k],n) for k,n in [('name',160),('ticker',40),('currency',3)])
        if not name or not ticker or not re.fullmatch('[A-Z]{3}',code or ''):
            raise ValueError('Expected a listing and currency')
        db.execute('INSERT INTO securities(name,ticker,currency) VALUES (?,?,?)',(name,ticker,code))
        if code!='EUR' and db.execute("SELECT 1 FROM market_series WHERE provider='ECB' AND enabled").fetchone():
            db.execute("""INSERT OR IGNORE INTO market_series(provider,currency,enabled,retry_at)
                          VALUES('ECB',?,1,0)""",(code,))
        return
    if action != 'price' or set(fields)!={'security','day','price'}:
        raise ValueError('Invalid market fields')
    key = identifier(fields['security'])
    row = db.execute('SELECT currency FROM securities WHERE id=?',(key,)).fetchone()
    if not row or not re.fullmatch('[A-Z]{3}',row[0] or ''):
        raise ValueError('Expected a listing currency')
    if not isinstance(fields['day'],str):
        raise ValueError('Expected date')
    day = ordinal(fields['day'])
    if day > date.today().toordinal():
        raise ValueError('Future price')
    db.execute("INSERT OR IGNORE INTO market_series(provider,security_id,currency) VALUES('Manual',?,?)",
               (key,row[0]))
    series, = db.execute("SELECT id FROM market_series WHERE provider='Manual' AND security_id=?",
                         (key,)).fetchone()
    text = fields['price']
    if text is None:
        if not db.execute('DELETE FROM market_points WHERE series_id=? AND day=?',(series,day)).rowcount:
            raise ValueError('No manual price')
        return
    if not isinstance(text,str) or not re.fullmatch(r'[0-9]{1,19}(?:\.[0-9]{1,18})?',text):
        raise ValueError('Expected a price')
    number,scale = fixed.coefficient(text)
    if number<=0:
        raise ValueError('Expected a positive price')
    db.execute(MERGE,(series,day,number,scale))


def prices(db, key, start, end, latest):
    for series,provider,divisor in db.execute("""
            SELECT id,provider,divisor FROM market_series s
            WHERE security_id=? AND (provider='Manual' OR EXISTS (
                SELECT 1 FROM security_ids i WHERE i.security_id=s.security_id AND i.type='EODHD:'||s.id
            )) ORDER BY provider='Manual' DESC""",(key,)):
        limit = ' ORDER BY day DESC LIMIT 1' if latest else ' ORDER BY day'
        for day,value,scale in db.execute("""
                SELECT day,value,scale FROM market_points
                WHERE series_id=? AND day BETWEEN ? AND ?""" + limit,(series,ordinal(start),ordinal(end))):
            yield iso(day),fixed.display(value,scale+(2 if divisor==100 else 0)),provider


def rates(db, start, end, *, latest=False, codes=None, related=()):
    """Project a range or just the newest common publications for the sidebar."""
    series = {code:key for code,key in db.execute(
        "SELECT currency,id FROM market_series WHERE provider='ECB'") if codes is None or code in codes}
    low,high = ordinal(start),ordinal(end)
    if latest:
        # An imported quote may complete a cross with an older ECB leg.
        days = {ordinal(row[0]) for row in related if start<=row[0]<=end}
        last = {}
        for code,key in series.items():
            day, = db.execute('SELECT max(day) FROM market_points WHERE series_id=? AND day<=?',
                              (key,high)).fetchone()
            if day:
                days.add(day)
                for other,previous in last.items():
                    if previous != day:
                        common, = db.execute("""
                            SELECT max(a.day) FROM market_points a JOIN market_points b ON b.day=a.day
                            WHERE a.series_id=? AND b.series_id=? AND a.day<=?
                        """,(key,other,min(previous,day))).fetchone()
                        if common:
                            days.add(common)
                last[key] = day
        ordered = sorted(days)
        batches = [ordered[i:i+500] for i in range(0,len(ordered),500)]
    else:
        batches = [(low,high)]
    for batch in batches:
        condition = 'BETWEEN ? AND ?'
        if latest:
            condition = 'IN (' + ','.join('?' for _ in batch) + ')'
        for code,key in series.items():
            for day,n,scale in db.execute(f"""
                    SELECT day,value,scale FROM market_points WHERE series_id=? AND day {condition}
                """,(key,*batch)):
                yield [iso(day),'EUR',code,fixed.display(n,scale),'ECB']
