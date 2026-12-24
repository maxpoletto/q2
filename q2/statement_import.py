"""Compare a local statement against one native register and apply reviewed decisions."""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, localcontext
from hashlib import sha256
import json

from . import edits, fixed, reconcile, statements

MAX_MATCHES = 50000


def dates(entry):
    return {date.fromisoformat(d).toordinal() for d in (entry['date'],entry['value_date']) if d}


def source(section):
    return 'Q2/'+section['format']+'/'+section['identity']


def signature(row, securities):
    if row.get('units','0')!='0':
        return ('units',securities.get((row['security_type'],row['security'])),row['units'])
    return ('cash',row['amount'])


def identifiers(db):
    keys = {}
    for kind,value,key in db.execute('SELECT type,identifier,security_id FROM security_ids'):
        previous = keys.setdefault((kind,value),key)
        if previous!=key:
            keys[kind,value] = None
    return keys


def compare(db, book, preview):
    """Add advisory comparisons from the open ledger, separate from posting decisions."""
    account = preview['account']
    if account and 'closing_date' in preview:
        cash = reconcile.latest(book.ledger,'cash_history','account_id',preview['closing_date'])
        preview['ledger_closing'] = cash.get(account,{}).get('amount','0')
    if not account or not preview['positions']:
        return
    day = preview.get('end') or max(p['date'] for p in preview['positions'])
    history = reconcile.latest(book.ledger,'position_history','position_id',day)
    ids = identifiers(db)
    held = defaultdict(Decimal)
    missing = {None}
    register_only = set()
    delta = defaultdict(Decimal)
    with localcontext(prec=64):
        for pid,row in history.items():
            if row['account_id']!=account:
                continue
            security = int(book.positions[pid]['security_id'] or 0)
            quantity = row['units']
            if quantity is None and row['register_units'] is not None:
                register_only.add(security)
                quantity = row['register_units']
            if quantity is None:
                missing.add(security)
            else:
                held[security] += Decimal(quantity)
        for row in preview['rows']:
            if not row['matches'] and row.get('units') and row['date']<=day:
                delta[ids.get((row['security_type'],row['security']))] += Decimal(row['units'])
        positions = []
        for position in preview['positions']:
            security = ids.get((position['security_type'],position['security']))
            projected = held[security]+delta[security]
            positions.append(dict(position,
                register_only=security in register_only,
                ledger=None if security in missing else format(held[security],'f'),
                projected=None if security in missing else format(projected,'f'),
                agrees=security not in missing and projected==Decimal(position['units'])))
        preview['positions'] = positions


def candidates(db, section, money, units):
    """Index a narrow slice of the ledger by signed amount or security and units."""
    rows = section['rows']
    result = [[] for _ in rows]
    if not rows:
        return result
    securities = identifiers(db)
    by_day = defaultdict(list)
    for i,row in enumerate(rows):
        key = signature(row,securities)
        for day in dates(row):
            by_day[day,key].append(i)
    days = [day for day,key in by_day]
    first = date.fromordinal(max(1,min(days)-7)).isoformat()
    last = date.fromordinal(min(date.max.toordinal(),max(days)+7)).isoformat()
    records = db.execute("""
        SELECT t.id, t.account_id, t.entered_date date, t.posted_date value_date, t.amount,
               t.kind, p.name, i.units, pos.security_id
        FROM transactions t JOIN accounts a ON a.id=t.account_id
        LEFT JOIN payees p ON p.id=t.payee_id
        LEFT JOIN investment_events i ON i.transaction_id=t.id
        LEFT JOIN positions pos ON pos.id=i.position_id
        WHERE a.currency=? AND t.kind IN ('cash','investment')
          AND (t.entered_date BETWEEN ? AND ? OR t.posted_date BETWEEN ? AND ?)
        ORDER BY t.id
        """,(section['currency'],first,last,first,last))
    count = 0
    for t in records:
        if t['kind']!='cash' and not section['investment']:
            continue
        amount = fixed.display(t['amount'],money)
        key = ('cash',amount)
        if t['units'] and t['security_id']:
            key = ('units',t['security_id'],fixed.display(t['units'],units))
        hits = {}
        for day in dates(t):
            for offset in range(-7,8):
                for i in by_day.get((day+offset,key),()):
                    hits[i] = min(abs(offset),hits.get(i,8))
        for i,distance in hits.items():
            count += 1
            if count>MAX_MATCHES:
                raise ValueError('Too many potential matches. Choose a shorter statement.')
            row = rows[i]
            if key[0]=='cash' and row.get('security') and t['security_id']:
                if securities.get((row['security_type'],row['security']))!=t['security_id']:
                    continue
            result[i].append(dict(account=str(t['account_id']),id=str(t['id']),amount=amount,
                name=t['name'],date=t['date'] or t['value_date'],distance=distance,
                basis='Security and units' if key[0]=='units' else 'Signed amount'))
    return result


def suggest(section, accounts, prior, matches):
    if prior:
        return prior,'Previously imported from this statement account.'
    scores = Counter()
    for options in matches:
        scores.update({m['account'] for m in options if m['distance']==0})
    best = scores.most_common(2)
    if best and (len(best)==1 or best[0][1]>best[1][1]):
        key,n = best[0]
        return key,f'{n} same-day ledger overlap{"s" if n!=1 else ""} in this account.'
    bank = section['bank']
    if section['format']=='CAMT.053':
        bank = bank[:4]
    named = [a['id'] for a in accounts if len(bank)>=4 and bank.casefold() in a['name'].casefold()]
    if len(named)==1:
        return named[0],'Institution matches the account name.'
    return None,'Choose the account for this statement.'


def review_rows(db, section, account, matches, money, issues):
    references = Counter(r['ref'] for r in section['rows'] if r['ref'])
    repeats = Counter((r['date'],r['amount'],r.get('security'),r.get('units')) for r in section['rows'])
    result = []
    for row,options in zip(section['rows'],matches):
        notes = []
        try:
            fixed.encode(row['amount'],money)
            for part in row['parts']:
                fixed.encode(part.get('amount'),money)
        except ValueError:
            issues.append(row['path']+' · Amount cannot be stored exactly.')
        ref = row['ref']
        linked = set()
        if references[ref]>1:
            notes.append('Repeated ID in this statement')
        if repeats[row['date'],row['amount'],row.get('security'),row.get('units')]>1:
            notes.append('Repeated amount and date')
        if account and ref:
            for value,transaction in db.execute("""
                SELECT d.amount,m.transaction_id FROM downloads d
                LEFT JOIN download_matches m ON m.download_id=d.id
                WHERE d.account_id=? AND d.fitid=?
                  AND (d.source IS NULL OR d.source NOT LIKE 'Q2/%' OR d.source=?)
                """,(account,ref,source(section))):
                linked.add(str(transaction))
                if fixed.display(value,money)!=row['amount']:
                    notes.append('ID with a different amount')
            if linked:
                notes.append('Previously seen ID')
        choices = [m for m in options if m['account']==account]
        for m in choices:
            m['same_id'] = m['id'] in linked
            m['entries'],transfer = db.execute("""
                SELECT count(*),max(e.transfer_ref IS NOT NULL OR EXISTS (
                    SELECT 1 FROM transfers WHERE entry_id=e.id OR other_entry_id=e.id
                    UNION ALL SELECT 1 FROM manual_transfers WHERE entry_id=e.id OR other_entry_id=e.id))
                FROM entries e WHERE e.transaction_id=?""",(m['id'],)).fetchone()
            m['transfer'] = bool(transfer)
        choices.sort(key=lambda m:(not m['same_id'],m['distance'],m['name']!=row['name']))
        if choices:
            notes.append(choices[0]['basis']+' within 7 days')
        result.append(dict(row,matches=choices,reason=' · '.join(dict.fromkeys(notes)),
                           choice='' if notes or section['investment'] else 'add'))
    return result


class File:
    def __init__(self, raw):
        self.digest = sha256(raw).hexdigest()
        self.sections = statements.parse(raw)

    def preview(self, db, index, account=None):
        if type(index) is not int or not 0<=index<len(self.sections):
            raise ValueError('Choose a statement.')
        s = self.sections[index]
        money,units = db.execute('SELECT money_scale,unit_scale FROM file_info').fetchone()
        revision = db.execute('SELECT revision FROM edit_state').fetchone()[0]
        accounts = [dict(id=str(key),name=name or f'Account {key}',closed=bool(closed))
                    for key,name,closed in db.execute("""
            SELECT a.id,coalesce(b.display_name,a.name),a.closed FROM accounts a
            LEFT JOIN account_settings b ON b.account_id=a.id
            WHERE a.currency=? ORDER BY a.closed,2 COLLATE NOCASE,a.id""",(s['currency'],))]
        prior = db.execute('SELECT account_id FROM downloads WHERE source=? LIMIT 1',
                           (source(s),)).fetchone() if s['identity'] else None
        prior = str(prior[0]) if prior else None
        matches = candidates(db,s,money,units)
        suggested,reason = suggest(s,accounts,prior,matches)
        if account is None:
            account = suggested
        if account is not None and account not in [a['id'] for a in accounts]:
            raise ValueError('Select an account in the statement currency.')
        batch = 'statement/'+s['format']+'/'+str(index)
        processed = bool(db.execute('SELECT 1 FROM import_batches WHERE kind=? AND sha256=?',
                                    (batch,self.digest)).fetchone())
        issues = list(s['issues'])
        if processed:
            issues.append('Already processed. This section cannot be imported twice.')
        if prior and prior!=account:
            issues.append('This statement account was previously imported to another account.')
        if s['investment']:
            issues.append('Preview only. Lot assignments and withholding need investment review.')
        if not s['rows']:
            issues.append('No booked entries.')
        rows = review_rows(db,s,account,matches,money,issues)
        sections = [dict(format=v['format'],suffix=v['suffix'],currency=v['currency'],
                         count=len(v['rows'])) for v in self.sections]
        result = dict(s,sections=sections,index=index,account=account,accounts=accounts,
                      suggested=suggested,suggestion=reason,revision=revision,issues=issues,
                      rows=rows,processed=processed,batch=batch)
        result['key'] = sha256(self.digest.encode()+json.dumps(result,sort_keys=True).encode()).hexdigest()
        return result

    def confirm(self, db, index, account, revision, key, choices):
        """Rebuild the exact preview under the caller's immediate write lock."""
        p = self.preview(db,index,account)
        if (type(revision) is not int or revision!=p['revision'] or key!=p['key']):
            raise edits.Conflict
        if (p['issues'] or not account or not isinstance(choices,list) or len(choices)!=len(p['rows'])):
            raise ValueError('Cannot confirm this statement.')
        used = set()
        for choice,row in zip(choices,p['rows']):
            if choice in ('skip','add'):
                continue
            if choice not in [m['id'] for m in row['matches']] or choice in used:
                raise ValueError('Choose a different existing transaction for each match.')
            used.add(choice)
        batch = db.execute("INSERT INTO import_batches VALUES(NULL,?,?,1,datetime('now'))",
                           (p['batch'],self.digest)).lastrowid
        scale = db.execute('SELECT money_scale FROM file_info').fetchone()[0]
        total = 0
        ids = []
        for i,(row,choice) in enumerate(zip(p['rows'],choices),1):
            if choice=='skip':
                db.execute("INSERT INTO import_findings(batch_id,code,source_keys) VALUES(?,'skip',?)",
                           (batch,json.dumps([i,row['path']])))
                continue
            amount = fixed.encode(row['amount'],scale)
            if choice=='add':
                transaction = post(db,p,row,amount,scale)
                total += amount
            else:
                transaction = int(choice)
            ids.append(str(transaction))
            download = db.execute("""
                INSERT INTO downloads(account_id,fitid,posted_date,amount,statement_payee,source)
                VALUES(?,?,?,?,?,?)""",(account,row['ref'],row['date'],amount,row['name'],source(p))).lastrowid
            db.execute('INSERT INTO download_matches VALUES(?,?)',(transaction,download))
            db.execute("INSERT INTO source_records VALUES(?,?,?,NULL,NULL,'downloads',?)",
                       (batch,'add' if choice=='add' else 'match',i,download))
        db.execute('UPDATE edit_state SET revision=revision+1')
        return dict(added=choices.count('add'),matched=len(used),skipped=choices.count('skip'),
                    total=fixed.display(total,scale),ids=ids)


def note(part):
    original = f"{part['original']} {part['original_currency']}" if 'original' in part else ''
    return ' · '.join(dict.fromkeys(v for v in (part.get('memo'),part.get('place'),original) if v))


def post(db, section, row, amount, scale):
    account = section['account']
    payee = db.execute('SELECT id FROM payees WHERE name=? ORDER BY id LIMIT 1',(row['name'],)).fetchone()
    key = payee[0] if payee else db.execute('INSERT INTO payees(name) VALUES(?)',(row['name'],)).lastrowid
    posted = row['value_date'] if section['format']=='Viseca CSV' else row['date']
    transaction = db.execute("""
        INSERT INTO transactions(account_id,kind,entity,entered_date,posted_date,amount,payee_id,
                                 reference,fi_note,source,order_id)
        SELECT ?,'cash','CashFlowTransaction',?,?,?,?,?,?,?,coalesce(max(order_id),0)+1
        FROM transactions WHERE account_id=? AND entered_date=?""",
        (account,row['date'],posted,amount,key,row['ref'],note(row),source(section),
         account,row['date'])).lastrowid
    parts = row['parts'] or [{}]
    for i,part in enumerate(parts,1):
        details = [part.get('name') if len(parts)>1 else '',note(part),part.get('ref')]
        memo = ' · '.join(dict.fromkeys(v for v in details if v))
        value = fixed.encode(part['amount'],scale) if len(parts)>1 else amount
        db.execute('INSERT INTO entries(transaction_id,sequence,amount,note) VALUES(?,?,?,?)',
                   (transaction,i,value,memo))
    return transaction
