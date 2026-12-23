"""Opt-in refresh of the public ECB archive and daily table."""

from datetime import datetime, timezone
from http.client import HTTPException
from secrets import token_hex
import sqlite3
from threading import Event, Thread

from . import eod, history, rates, reconcile
from .market import currency
from .quicken import BackupError


def publication_day(now):
    # Wait through the ECB afternoon publication window before checking today.
    day = now.date().toordinal() - (now.hour < 16)
    return day - max(0,(day-1)%7-4)


class Updates:
    def __init__(self, book):
        self.book = book
        self.store = book.store
        self.start = history.ordinal(book.start) if book.start else None
        self.opening = {int(book.positions[r['position_id']]['security_id'])
                        for r in reconcile.records(book.ledger,'position_history')
                        if r['date']==book.start and r['units'] not in ('0',None)
                        and book.positions[r['position_id']]['security_id']}
        self.wake = Event()
        self.stop = Event()
        self.worker = Thread(target=self._loop, daemon=True)

    def start_worker(self):
        self.worker.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.worker.is_alive():
            self.worker.join(timeout=1)

    def _loop(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                self.run_once(datetime.now(timezone.utc))
            except (BackupError,sqlite3.Error,OSError,ValueError):
                # File in use or replaced. Never log a path or a request.
                pass
            self.wake.wait(600)

    def configure(self, command):
        if command not in ('enable','pause','refresh'):
            raise ValueError('Expected an update command')
        with history.connect(*self.store,write=True) as db:
            if command=='pause':
                db.execute("""UPDATE market_series SET enabled=0,lease=NULL,lease_until=NULL
                              WHERE provider='ECB'""")
            else:
                codes = db.execute('SELECT currency FROM accounts UNION SELECT currency FROM securities')
                db.executemany("""INSERT OR IGNORE INTO market_series(provider,currency)
                                  VALUES('ECB',?)""",((code,) for code, in codes if currency(code) and code!='EUR'))
                db.execute("""UPDATE market_series SET enabled=1,retry_at=0 WHERE provider='ECB'""")
                rates.history.cache_clear()
        self.wake.set()

    def status(self):
        now = datetime.now(timezone.utc)
        with history.connect(*self.store) as db:
            series = []
            for row in db.execute("""
                    SELECT *, (SELECT min(day) FROM market_points WHERE series_id=s.id) oldest,
                              (SELECT max(day) FROM market_points WHERE series_id=s.id) newest
                    FROM market_series s WHERE provider='ECB' ORDER BY currency"""):
                item = {key:history.iso(row[key]) for key in
                        ('oldest','newest','checked_from','checked_to','gap')}
                item.update(currency=row['currency'],enabled=bool(row['enabled']),
                            failures=row['failures'],success=row['last_success'],
                            busy=bool(row['lease_until'] and row['lease_until']>now.timestamp()),
                            pending=row['retry_at']==0 and bool(row['enabled']))
                series.append(item)
            rows = list(history.rates(db,'0001-01-01',now.date().isoformat(),latest=True,
                                      related=self.book.quotes+self.book.rates))
            listings = eod.summary(eod.listings(db),self.start,now)
        return dict(enabled=any(s['enabled'] for s in series),series=series,rates=rows,
                    listings=listings,configured=eod.configured())

    def _claim(self, now, end, lease):
        stamp = int(now.timestamp())
        with history.connect(*self.store,write=True) as db:
            series = list(db.execute("SELECT * FROM market_series WHERE provider='ECB' AND enabled"))
            if any((r['lease_until'] or 0)>stamp for r in series):
                return []
            due = [r for r in series if (r['retry_at'] or 0)<=stamp and
                   (r['retry_at']==0 or (r['checked_to'] or 0)<end)]
            if due:
                db.executemany("UPDATE market_series SET lease=?,lease_until=? WHERE id=?",
                               ((lease,stamp+180,r['id']) for r in due))
            return due

    def run_once(self, now):
        self._ecb(now)
        eod.run(self.store,self.start,self.opening,now,self.stop)

    def _ecb(self, now):
        end = publication_day(now)
        lease = token_hex(16)
        due = self._claim(now,end,lease)
        if not due:
            return
        initial = max(history.ordinal('1999-01-04'),min(self.start or end,end))
        start = min(max(initial,(r['gap'] or r['checked_to'] or initial)-7) for r in due)
        try:
            daily = all(r['checked_to']==end-1 and not r['gap'] and r['retry_at']!=0 for r in due)
            if daily:
                table = rates.fetch()
                stamp = table[0][0]
                if history.ordinal(stamp)!=end:
                    raise ValueError('Unexpected publication')
                tables = {stamp:{code:(n,scale) for _,code,n,scale in table}}
                start = end
            else:
                wanted = {r['currency'] for r in due}
                tables = rates.interval(history.iso(start),history.iso(end),wanted)
            self._publish(now,lease,due,tables,start,end)
        except (OSError,HTTPException,ValueError,sqlite3.Error):
            with history.connect(*self.store,write=True) as db:
                for r in due:
                    delay = min(21600,300*2**min(r['failures'],7))
                    db.execute("""UPDATE market_series SET failures=failures+1,lease=NULL,
                                  lease_until=NULL,retry_at=? WHERE id=? AND lease=?""",
                               (int(now.timestamp())+delay,r['id'],lease))

    def _publish(self,now,lease,due,tables,start,end):
        with history.connect(*self.store,write=True) as db:
            for row in due:
                key,code = row['id'],row['currency']
                if not db.execute('SELECT 1 FROM market_series WHERE id=? AND enabled AND lease=?',
                                  (key,lease)).fetchone():
                    continue
                points = [(key,history.ordinal(day),*table[code]) for day,table in tables.items()
                          if code in table]
                db.executemany(history.MERGE,points)
                # A publication without a rate is a gap, a non-publication day isn't.
                gap = next((history.ordinal(day) for day,t in tables.items()
                            if code not in t and history.ordinal(day)>=start),None)
                db.execute("""UPDATE market_series SET checked_from=?,checked_to=?,gap=?,last_success=?,
                              failures=0,lease=NULL,lease_until=NULL,retry_at=NULL WHERE id=?""",
                           (min(row['checked_from'] or start,start),end,gap,now.isoformat(),key))
