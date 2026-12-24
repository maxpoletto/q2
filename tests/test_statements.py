"""Synthetic statements. Never take account numbers or transaction text from a real export."""
import unittest

from q2.statements import parse, MAX_BYTES


def statement(entries='', closing='12.30', account='fake-1234'):
    return f"""<Stmt><Id>S1</Id><Acct><Id><IBAN>{account}</IBAN></Id><Ccy>EUR</Ccy>
        <Svcr><FinInstnId><BICFI>FAKECH00</BICFI></FinInstnId></Svcr></Acct>
        <Bal><Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">10</Amt>
        <CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2000-12-31</Dt></Dt></Bal>
        <Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">{closing}</Amt>
        <CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2001-01-31</Dt></Dt></Bal>{entries}</Stmt>"""


def booking(amount='2.30', side='CRDT', ref='A', status='BOOK', details='', day='2001-01-02'):
    return f"""<Ntry><Amt Ccy="EUR">{amount}</Amt><CdtDbtInd>{side}</CdtDbtInd>
        <Sts>{status}</Sts><BookgDt><Dt>{day}</Dt></BookgDt><ValDt><Dt>2001-01-03</Dt></ValDt>
        <AcctSvcrRef>{ref}</AcctSvcrRef><AddtlNtryInf>Shop &amp; Co</AddtlNtryInf>
        <NtryDtls>{details}</NtryDtls></Ntry>"""


def xml(body):
    return ('<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.04">'
            '<BkToCstmrStmt>'+body+'</BkToCstmrStmt></Document>').encode()


BATCH = ''.join(f"""<TxDtls><Refs><AcctSvcrRef>item-{i}</AcctSvcrRef></Refs>
    <AmtDtls><TxAmt><Amt Ccy="EUR">{value}</Amt></TxAmt></AmtDtls>
    <RltdPties><Cdtr><Nm>Shop {i}</Nm></Cdtr></RltdPties></TxDtls>"""
    for i,value in enumerate(['0.1','0.2']))
CARD = ('\ufeffTransactionId,CardId,Date,ValutaDate,Amount,Currency,OriginalAmount,OriginalCurrency,'
        'MerchantName,MerchantPlace,MerchantCountry,StateType,Details,Type,Exchange Rate\r\n'
        'trans1,masked77,2001-01-03 12:00:00,2001-01-04 00:00:00,1.200,EUR,2.0,USD,'
        '"Café, Bar",City,US,BOOKED,"first\nsecond",merchant,0.6\r\n'
        'trans2,,2001-01-03,2001-01-03,-3,EUR,-3,EUR,,,,BOOKED,Payment,merchant,1\r\n').encode()
BANK = """<STMTRS><CURDEF>EUR</CURDEF><BANKACCTFROM><BANKID>11</BANKID>
    <ACCTID>11112222</ACCTID></BANKACCTFROM><BANKTRANLIST><STMTTRN>
    <TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20010102093000.000[-5:EST]</DTPOSTED>
    <TRNAMT>-3.10</TRNAMT><FITID>ZZ</FITID><NAME>Rail</NAME></STMTTRN>
    </BANKTRANLIST></STMTRS>"""
INV = """<INVSTMTRS><CURDEF>USD<INVACCTFROM><BROKERID>example.org<ACCTID>ABC3456</INVACCTFROM>
    <INVTRANLIST><DTSTART>20010101<DTEND>20010131<REINVEST><INVTRAN>
    <FITID>X<DTTRADE>20010102235959.000[-5:EST]<MEMO>Test dividend</INVTRAN>
    <SECID><UNIQUEID>TESTCUSIP<UNIQUEIDTYPE>CUSIP</SECID><INCOMETYPE>DIV
    <TOTAL>10.20<UNITS>1.01<UNITPRICE>10.099</REINVEST>
    <INVBANKTRAN><STMTTRN><DTPOSTED>20010103<TRNAMT>-5<FITID>X</STMTTRN></INVBANKTRAN>
    </INVTRANLIST><INVPOSLIST><POSMF><INVPOS><SECID><UNIQUEID>TESTCUSIP
    <UNIQUEIDTYPE>CUSIP</SECID><UNITS>42.2<UNITPRICE>30<MKTVAL>1266<DTPRICEASOF>20010131
    </INVPOS></POSMF></INVPOSLIST></INVSTMTRS>"""


def sgml(body):
    return ('OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nCHARSET:1252\r\n\r\n<OFX>'
            +body+'</OFX>').encode('cp1252')


class StatementTests(unittest.TestCase):
    def test_camt_signed_totals_batches_and_pending(self):
        body = booking('0.30','DBIT',details=BATCH)+'\n'+booking('2.60',ref='B')+booking(status='PDNG')
        a,b = parse(xml(statement(body)+statement(booking(),account='another')))
        self.assertEqual(a['total'],'2.3')
        self.assertEqual(a['difference'],'0')
        self.assertEqual(a['pending'],1)
        self.assertEqual(len(a['rows']),2)
        first = a['rows'][0]
        self.assertEqual(first['date'],'2001-01-02')
        self.assertEqual(first['value_date'],'2001-01-03')
        self.assertEqual(first['amount'],'-0.3')
        self.assertEqual([d['amount'] for d in first['parts']],['-0.1','-0.2'])
        self.assertEqual(first['parts'][0]['name'],'Shop 0')
        self.assertNotEqual(a['identity'],b['identity'])
        self.assertNotIn('fake-1234',str(a))
        self.assertEqual(b['rows'][0]['name'],'Shop & Co')

    def test_camt_reversal_and_exceptions(self):
        e = booking('1','DBIT',status='<Cd>BOOK</Cd>').replace('<Sts>', '<RvslInd>true</RvslInd><Sts>')
        a, = parse(xml(statement(e)))
        self.assertTrue(a['rows'][0]['reversal'])
        self.assertEqual(a['difference'],'-3.3')
        self.assertEqual(a['rows'][0]['amount'],'-1')
        self.assertTrue(a['issues'])
        b, = parse(xml(statement(booking(details=BATCH))))
        self.assertTrue(b['issues'])
        for bad in (booking('-5'),booking('NaN'),booking(side='X'),booking(status='OTHER'),
                    booking(day='2001-02-31'),booking().replace('EUR','CHF')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'Ntry'):
                parse(xml(statement(bad)))

    def test_viseca_signed_booked_amounts_and_multiline(self):
        s, = parse(CARD)
        a,b = s['rows']
        self.assertEqual((a['name'],a['amount'],a['original'],a['original_currency']),
                         ('Café, Bar','-1.2','-2','USD'))
        self.assertEqual(a['memo'],'first\nsecond')
        self.assertEqual(b['amount'],'3')
        self.assertEqual(b['name'],'Payment')
        self.assertEqual(s['total'],'1.8')
        self.assertEqual(parse(CARD.replace(b'BOOKED',b'PENDING',1))[0]['pending'],1)
        for bad in (CARD.replace(b'BOOKED',b'OTHER'),CARD.replace(b'1.200',b'1e3'),
                    CARD.replace(b'2001-01-03',b'03/01/01'),CARD.replace(b'Payment',b'Bad,field')):
            with self.assertRaisesRegex(ValueError,'line'):
                parse(bad)

    def test_investment_bundle_and_cash_xml(self):
        first,second = parse(sgml(INV+INV.replace('ABC3456','DEF7890')))
        self.assertTrue(first['investment'])
        self.assertNotEqual(first['identity'],second['identity'])
        self.assertEqual(first['positions'][0]['units'],'42.2')
        trade,cash = first['rows']
        self.assertEqual((trade['kind'],trade['date'],trade['amount'],trade['gross'],trade['units']),
                         ('REINVEST','2001-01-02','0','10.2','1.01'))
        self.assertEqual(cash['amount'],'-5')
        self.assertEqual(trade['security'],'TESTCUSIP')
        bank, = parse(('<OFX>'+BANK+'</OFX>').encode())
        self.assertFalse(bank['investment'])
        self.assertEqual(bank['rows'][0]['amount'],'-3.1')
        corrected = BANK.replace('</STMTTRN>','<CORRECTFITID>XX</CORRECTFITID></STMTTRN>')
        self.assertTrue(parse(('<OFX>'+corrected+'</OFX>').encode())[0]['issues'])
        with self.assertRaises(ValueError):
            parse(sgml(INV.replace('REINVEST','UNKNOWNTRADE')))

    def test_reject_malformed_and_oversize_without_echoing_data(self):
        for bad in (b'',b'PRIVATE',b'<OFX>',b'<OFX/>',b'<!DOCTYPE OFX><OFX/>',
                    b'<!DOCTYPE Document>'+xml(statement()),b'X'*(MAX_BYTES+1),
                    sgml(INV.replace('</INVTRAN>','</PRIVATE>')),b'<x>PRIVATE</x>'):
            with self.assertRaises(ValueError) as error:
                parse(bad)
            self.assertNotIn('PRIVATE',str(error.exception))

    def test_camt_incomplete_or_unusual_details(self):
        detail = """<TxDtls><Amt Ccy="EUR">2.30</Amt><AmtDtls>
        <InstdAmt><Amt Ccy="USD">2.41</Amt></InstdAmt></AmtDtls></TxDtls>"""
        batched = '<Btch><NbOfTxs>3</NbOfTxs></Btch>'+detail+'<TxDtls/>'
        body = statement(booking(details=batched))
        body = body.replace('<Bal>','<Bal><Tp><CdOrPrtry><Cd>OTHER</Cd></CdOrPrtry></Tp></Bal><Bal>')
        a, = parse(xml(body.replace('CLBD','OPBD')))
        self.assertEqual(len(a['issues']),3)
        self.assertEqual(a['rows'][0]['parts'][0]['original'],'2.41')
        with self.assertRaisesRegex(ValueError,'currency'):
            parse(xml(body.replace('<Ccy>EUR','<Ccy>EUR1')))
        with self.assertRaisesRegex(ValueError,'one card'):
            parse(CARD.replace(b'trans2,,',b'trans2,second,'))

    def test_ofx_structure_dates_and_security_catalog(self):
        catalog = ('<SECINFO><SECID><UNIQUEID>TESTCUSIP<UNIQUEIDTYPE>CUSIP</SECID>'
                   '<TICKER>TEST</SECINFO>')
        security, = parse(sgml('<STATUS><CODE>0</STATUS>'+INV+catalog))
        self.assertEqual(security['positions'][0]['ticker'],'TEST')
        bank = BANK.replace('STMTRS','CCSTMTRS').replace('BANKACCTFROM','CCACCTFROM')
        closing = '<LEDGERBAL><BALAMT>20</BALAMT><DTASOF>20010102</DTASOF></LEDGERBAL>'
        card, = parse(('<OFX>'+bank.replace('</CCSTMTRS>',closing+'</CCSTMTRS>')+'</OFX>').encode())
        self.assertEqual(card['closing'],'20')
        for bad in ('<STATUS><CODE>1</STATUS>'+INV, INV.replace('20010101','20011132'),
                    INV.replace('20010101','tomorrow'), INV.replace('INVTRANLIST','X'),
                    INV.replace('STMTTRN','X'), INV.replace('REINVEST','BUYMF'),
                    INV.replace('<TOTAL>','<INVALID!>')):
            with self.assertRaises(ValueError):
                parse(sgml(bad))
        for bad in (sgml(INV).replace(b'DATA:OFXSGML',b'DATA:TXT'),
                    sgml(INV).replace(b'</OFX>',b''),('<OFX>'+BANK.replace('STMTTRN','X')+'</OFX>').encode()):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_reject_multiple_transaction_lists_in_one_response(self):
        with self.assertRaisesRegex(ValueError,'transaction list'):
            parse(('<OFX>'+BANK.replace('<BANKTRANLIST>','<BANKTRANLIST/><BANKTRANLIST>')+'</OFX>').encode())
