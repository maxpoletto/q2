"""Bounded local statement adapters. Only normalized rows leave the parser."""
import csv
from datetime import date, datetime
from decimal import Decimal, localcontext
from hashlib import sha256
from io import StringIO
import re
import xml.etree.ElementTree as ET

from .fixed import coefficient, display

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10000


def number(raw):
    if not raw or len(raw)>48 or not re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]+)?',raw):
        raise ValueError('Invalid decimal')
    coefficient(raw)
    return Decimal(raw)


def text(n):
    return display(*coefficient(n))


def currency(code):
    if not code or not re.fullmatch('[A-Z]{3}',code):
        raise ValueError('Missing or invalid currency')
    return code


def iso(raw):
    if not raw or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[ T].+)?',raw):
        raise ValueError('Invalid statement date')
    try:
        return datetime.fromisoformat(raw).date().isoformat()
    except ValueError:
        raise ValueError('Invalid statement date') from None


def section(kind, code, bank='', account='', investment=False):
    identity = sha256('\0'.join([kind,bank,account]).encode()).hexdigest() if account else ''
    return dict(format=kind,currency=currency(code),bank=bank,identity=identity,
                suffix=account[-4:] if len(account)>4 else '',investment=investment,
                rows=[],issues=[],positions=[],pending=0)


def row(path, day, amount, name, ref, **fields):
    return dict(path=path,date=day,amount=text(amount),name=name or 'No description',ref=ref,
                **{'value_date':None,'memo':'','parts':[],'kind':'Cash',**fields})


def value(node, path):
    return (node.findtext(path) or '').strip()


def signed(raw, side):
    n = number(raw)
    if n<0 or side not in ('DBIT','CRDT'):
        raise ValueError('Invalid debit or credit')
    return n if side=='CRDT' else -n


def camt_amount(node, code):
    amt = node.find('Amt')
    if amt is None or amt.get('Ccy')!=code:
        raise ValueError('Missing amount or unexpected currency')
    return signed(amt.text,value(node,'CdtDbtInd'))


def when(node, path):
    return iso(value(node,path+'/Dt') or value(node,path+'/DtTm'))


def detail(node, side, code):
    party = 'RltdPties/'+('Cdtr' if side=='DBIT' else 'Dbtr')
    name = value(node,party+'/Nm') or value(node,party+'/Pty/Nm')
    memo = ' · '.join(filter(None,[value(node,'RmtInf/Ustrd'),value(node,'RmtInf/Strd/CdtrRefInf/Ref'),
                                  value(node,'AddtlTxInf')]))
    ref = value(node,'Refs/AcctSvcrRef') or value(node,'Refs/TxId')
    amt = node.find('Amt')
    if amt is None:
        amt = node.find('AmtDtls/TxAmt/Amt')
    original = node.find('AmtDtls/InstdAmt/Amt')
    if amt is None:
        amt = original
    part = dict(name=name or memo,ref=ref,memo=memo)
    direction = value(node,'CdtDbtInd') or side
    if amt is not None and amt.get('Ccy')==code:
        part['amount'] = text(signed(amt.text,direction))
    if original is not None and original.get('Ccy')!=code:
        part.update(original=text(signed(original.text,direction)),original_currency=currency(original.get('Ccy')))
    return part


def camt_entry(s, e, path):
    status = value(e,'Sts/Cd') or value(e,'Sts')
    if status in ('PDNG','INFO'):
        s['pending'] += 1
        return
    if status!='BOOK':
        raise ValueError('Unsupported booking status')
    amount = camt_amount(e,s['currency'])
    parts = [detail(t,value(e,'CdtDbtInd'),s['currency']) for t in e.findall('NtryDtls/TxDtls')]
    first = parts[0] if len(parts)==1 else {}
    note = value(e,'AddtlNtryInf')
    name = first.get('name') or note
    if len(parts)>1:
        name = f'Batch · {len(parts)} payments'
        if any('amount' not in p for p in parts) or sum(Decimal(p['amount']) for p in parts)!=amount:
            s['issues'].append(path+' · Batch details do not add up in the account currency.')
    count = value(e,'NtryDtls/Btch/NbOfTxs')
    if count and count!=str(len(parts)) and not (count=='1' and not parts):
        s['issues'].append(path+' · Incomplete batch.')
    ref = value(e,'AcctSvcrRef') or value(e,'NtryRef') or first.get('ref','')
    s['rows'].append(row(path,when(e,'BookgDt'),amount,name,ref,parts=parts,
        memo=' · '.join(dict.fromkeys(t for t in [first.get('memo'),note] if t and t!=name)),
        reversal=value(e,'RvslInd') in ('true','1'),
        value_date=when(e,'ValDt') if e.find('ValDt') is not None else None))


def camt(root):
    for i,stmt in enumerate(root.findall('BkToCstmrStmt/Stmt'),1):
        account = value(stmt,'Acct/Id/IBAN') or value(stmt,'Acct/Id/Othr/Id')
        bank = value(stmt,'Acct/Svcr/FinInstnId/BICFI') or value(stmt,'Acct/Svcr/FinInstnId/BIC')
        s = section('CAMT.053',value(stmt,'Acct/Ccy'),bank,account)
        s['statement_id'] = value(stmt,'Id')
        for bal in stmt.findall('Bal'):
            key = {'OPBD':'opening','CLBD':'closing'}.get(value(bal,'Tp/CdOrPrtry/Cd'))
            if key:
                if key in s:
                    s['issues'].append('Several balances of the same type.')
                s[key] = text(camt_amount(bal,s['currency']))
                s[key+'_date'] = when(bal,'Dt')
        for j,e in enumerate(stmt.findall('Ntry'),1):
            path = f'Stmt {i} / Ntry {j}'
            try:
                camt_entry(s,e,path)
            except ValueError as exc:
                raise ValueError(f'{path} · {exc}') from None
        yield s


CARD_FIELDS = set('TransactionId CardId Date ValutaDate Amount Currency OriginalAmount '
                  'OriginalCurrency MerchantName StateType Details Type'.split())


def viseca(raw):
    reader = csv.DictReader(StringIO(raw,newline=''),strict=True)
    names = reader.fieldnames or []
    if not CARD_FIELDS.issubset(names) or len(names)!=len(set(names)):
        raise ValueError('Unrecognized CSV headers. Expected a Viseca transaction export.')
    items = []
    cards = set()
    codes = set()
    pending = 0
    for fields in reader:
        path = f'CSV line {reader.line_num}'
        try:
            if None in fields or None in fields.values():
                raise ValueError('Wrong number of columns')
            if fields['StateType']=='PENDING':
                pending += 1
                continue
            if fields['StateType']!='BOOKED' or fields['Type']!='merchant':
                raise ValueError('Unsupported card status or type')
            codes.add(currency(fields['Currency']))
            if fields['CardId']:
                cards.add(fields['CardId'])
            # A positive card purchase increases the liability.
            items.append(row(path,iso(fields['Date']),-number(fields['Amount']),
                fields['MerchantName'] or fields['Details'],fields['TransactionId'],
                value_date=iso(fields['ValutaDate']),memo=fields['Details'],
                original=text(-number(fields['OriginalAmount'])),
                original_currency=currency(fields['OriginalCurrency']),
                rate=fields.get('Exchange Rate',''),place=fields.get('MerchantPlace','')))
        except ValueError as exc:
            raise ValueError(f'{path} · {exc}') from None
    if len(codes)!=1 or len(cards)>1:
        raise ValueError('Expected one booked currency and one card per export.')
    s = section('Viseca CSV',codes.pop(),'Viseca',next(iter(cards),''))
    s.update(rows=items,pending=pending)
    yield s


def sgml(raw):
    """OFX 1.x has closed aggregates but normally omits scalar end tags."""
    head,sep,body = raw.partition('<OFX>')
    if not sep or 'DATA:OFXSGML' not in head or len(head)>2048:
        raise ValueError('Unrecognized OFX header')
    body = sep+body.strip()
    tags = re.split(r'(<[^<>]{1,80}>)',body)
    containers = set(re.findall(r'</([A-Z0-9_.-]+)>',body))
    stack = [ET.Element('file')]
    for i in range(1,len(tags),2):
        token = tags[i][1:-1]
        content = tags[i+1].strip()
        if not re.fullmatch(r'/?[A-Z0-9_.-]+',token) or '<' in content or len(stack)>48:
            raise ValueError('Malformed OFX tag')
        if token.startswith('/'):
            if len(stack)<2 or stack.pop().tag!=token[1:] or content:
                raise ValueError('Unbalanced OFX aggregate')
        else:
            node = ET.SubElement(stack[-1],token)
            if content:
                node.text = content.replace('&amp;','&').replace('&lt;','<').replace('&gt;','>')
            if token in containers:
                stack.append(node)
    if tags[0] or len(stack)!=1 or len(stack[0])!=1 or 'OFX' not in containers:
        raise ValueError('Incomplete OFX document')
    return stack[0][0]


def ofx_date(raw):
    if not re.fullmatch(r'[0-9]{8}(?:[0-9]{6}(?:\.[0-9]+)?(?:\[[^\]]+\])?)?',raw):
        raise ValueError('Invalid OFX date')
    try:
        return date.fromisoformat(raw[:8]).isoformat()
    except ValueError:
        raise ValueError('Invalid OFX date') from None


def security(node, catalog):
    key = value(node,'SECID/UNIQUEID')
    kind = value(node,'SECID/UNIQUEIDTYPE')
    return dict(security=key,security_type=kind,ticker=catalog.get((kind,key),''))


def ofx_entry(node, path, catalog, issues):
    kind = node.tag
    if kind in ('STMTTRN','INVBANKTRAN'):
        t = node if kind=='STMTTRN' else node.find('STMTTRN')
        if t is None:
            raise ValueError('Missing bank transaction')
        if value(t,'CORRECTFITID') or value(t,'CORRECTACTION'):
            issues.append(path+' · Correction requires manual review.')
        memo = value(t,'MEMO')
        return row(path,ofx_date(value(t,'DTPOSTED')),number(value(t,'TRNAMT')),
                   value(t,'NAME') or memo,value(t,'FITID'),kind=kind,memo=memo)
    parent = {'BUYSTOCK':'INVBUY','BUYMF':'INVBUY','SELLMF':'INVSELL','SELLSTOCK':'INVSELL'}.get(kind)
    if not parent and kind not in ('INCOME','REINVEST','INVEXPENSE'):
        raise ValueError('Unsupported investment event')
    trade = node.find(parent) if parent else node
    if trade is None:
        raise ValueError('Missing trade')
    sec = security(trade,catalog)
    gross = number(value(trade,'TOTAL'))
    memo = value(trade,'INVTRAN/MEMO')
    settlement = value(trade,'INVTRAN/DTSETTLE')
    return row(path,ofx_date(value(trade,'INVTRAN/DTTRADE')),0 if kind=='REINVEST' else gross,
        sec['ticker'] or memo or kind,value(trade,'INVTRAN/FITID'),kind=kind,memo=memo,
        value_date=ofx_date(settlement) if settlement else None,gross=text(gross),
        units=text(number(value(trade,'UNITS') or '0')),price=value(trade,'UNITPRICE'),
        income=value(trade,'INCOMETYPE'),fees=value(trade,'FEES'),
        withholding=value(trade,'WITHHOLDING'),**sec)


def ofx(root):
    for status in root.iter('STATUS'):
        if value(status,'CODE')!='0':
            raise ValueError('OFX contains an unsuccessful response')
    catalog = {}
    for info in root.iter('SECINFO'):
        sec = security(info,{})
        catalog[sec['security_type'],sec['security']] = value(info,'TICKER')
    for i,stmt in enumerate((s for s in root.iter() if s.tag in ('STMTRS','CCSTMTRS','INVSTMTRS')),1):
        portfolio = stmt.tag=='INVSTMTRS'
        source = {'INVSTMTRS':'INVACCTFROM','CCSTMTRS':'CCACCTFROM','STMTRS':'BANKACCTFROM'}[stmt.tag]
        bank = value(stmt,source+'/BROKERID') or value(stmt,source+'/BANKID') or value(root,'.//FI/ORG')
        s = section('QFX',value(stmt,'CURDEF'),bank,value(stmt,source+'/ACCTID'),portfolio)
        groups = stmt.findall('INVTRANLIST' if portfolio else 'BANKTRANLIST')
        if len(groups)!=1:
            raise ValueError('Expected one OFX transaction list per statement.')
        group, = groups
        for j,node in enumerate(group,1):
            if node.tag in ('DTSTART','DTEND'):
                s['start' if node.tag=='DTSTART' else 'end'] = ofx_date(node.text or '')
                continue
            path = f'Statement {i} / event {j}'
            try:
                if not portfolio and node.tag!='STMTTRN':
                    raise ValueError('Unexpected bank record')
                s['rows'].append(ofx_entry(node,path,catalog,s['issues']))
            except ValueError as exc:
                raise ValueError(f'{path} · {exc}') from None
        if portfolio:
            for p in stmt.findall('INVPOSLIST/*/INVPOS'):
                s['positions'].append(dict(units=text(number(value(p,'UNITS'))),
                    price=value(p,'UNITPRICE'),market_value=value(p,'MKTVAL'),
                    date=ofx_date(value(p,'DTPRICEASOF')),**security(p,catalog)))
            s['available_cash'] = value(stmt,'INVBAL/AVAILCASH')
        elif value(stmt,'LEDGERBAL/BALAMT'):
            s.update(closing=text(number(value(stmt,'LEDGERBAL/BALAMT'))),
                     closing_date=ofx_date(value(stmt,'LEDGERBAL/DTASOF')))
        yield s


def parse(raw):
    if not raw or len(raw)>MAX_BYTES or b'\0' in raw:
        raise ValueError('Select a nonempty statement up to 5 MiB.')
    try:
        codec = 'cp1252' if raw.startswith(b'OFXHEADER:') and b'CHARSET:1252' in raw[:2048] else 'utf-8-sig'
        data = raw.decode(codec).strip()
        if '<!' in data and (data.startswith('<') or data.startswith('OFXHEADER:')):
            raise ValueError('DTDs, entities and comments are unsupported.')
        if data.startswith('OFXHEADER:'):
            adapter = ofx(sgml(data))
        elif data.startswith('<'):
            root = ET.fromstring(data)
            for node in root.iter():
                node.tag = node.tag.split('}')[-1]
            if root.tag=='OFX':
                adapter = ofx(root)
            elif root.tag=='Document' and root.find('BkToCstmrStmt') is not None:
                adapter = camt(root)
            else:
                raise ValueError('Expected CAMT.053 or OFX.')
        else:
            adapter = viseca(data)
        with localcontext(prec=64):
            result = list(adapter)
            if not result or len(result)>64 or sum(len(s['rows']) for s in result)>MAX_ROWS:
                raise ValueError('Expected 1–64 statements and at most 10,000 entries.')
            for s in result:
                entries = s['rows']
                days = [e['date'] for e in entries]
                s.setdefault('start',min(days,default=None))
                s.setdefault('end',max(days,default=None))
                s['total'] = text(sum((Decimal(e['amount']) for e in entries),Decimal(0)))
                if 'opening' in s and 'closing' in s:
                    diff = Decimal(s['opening'])+Decimal(s['total'])-Decimal(s['closing'])
                    s['difference'] = text(diff)
                    if diff:
                        s['issues'].append('Opening plus booked movements differs from closing balance.')
            return result
    except (UnicodeError,ET.ParseError,csv.Error):
        raise ValueError('Malformed or unsupported statement encoding or structure.') from None
