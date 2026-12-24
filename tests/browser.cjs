// Run from the project root. Playwright and Chromium are dev-only.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const assert = require('node:assert/strict');

async function serve(mode) {
    const child = spawn('python3', ['-u', '-c', `
from tests.fixtures import BASIC, DESTINATION, EVIDENCE, HEADER, LISTING, OPENINGS, PRICES, WEEKEND, sample
from q2.quicken import open_backup
from q2.snapshot import snapshot, load
from q2 import native
from q2 import rates
from tempfile import TemporaryDirectory
from pathlib import Path
from q2.server import RegisterServer
import sys, os
os.environ.pop('Q2_EODHD_TOKEN',None)
if sys.argv[1]=='market':
    from q2 import eod
    from io import BytesIO
    import json
    os.environ['Q2_EODHD_TOKEN']='synthetic-only'
    def response(url,timeout):
        if '/search/' in url:
            return BytesIO(json.dumps([LISTING]).encode())
        return BytesIO(PRICES)
    eod.open_url = response
def fixture_rates():
    return [('2025-02-21','USD',110,2),('2025-02-21','CHF',93,2),('2025-02-21','JPY',157,0)]
rates.fetch = fixture_rates
def fixture_history(day):
    assert day == '2001-01-03'
    return [(day,'USD',167,2)]
rates.fetch_on = fixture_history
from functools import lru_cache
@lru_cache(maxsize=1)
def archive(today):
    return ['USD','CAD','GBP'],{'2001-01-02':'1.5,1.2,0.75','2001-01-03':'1.67,1.6,0.78'}
rates.history = archive
changes = """
    UPDATE ZACCOUNT SET ZTYPENAME='CHECKING', ZACTIVE=1;
    UPDATE ZACCOUNT SET ZTYPENAME='BROKERAGENORMAL' WHERE Z_PK=3;
    UPDATE ZACCOUNT SET ZACTIVE=0 WHERE Z_PK=2;
    UPDATE ZUSERPAYEE SET ZNAME='Railway <img src=x onerror=alert(1)>';
    UPDATE ZTRANSACTION SET ZNOTE='Station ticket' WHERE Z_PK=100;
    INSERT INTO ZACCOUNT (Z_PK,ZNAME,ZCURRENCY,ZACTIVE,ZCLOSED) VALUES(4,'Dormant','GBP',0,0);
    INSERT INTO ZFOREXQUOTE VALUES(1,'EUR','USD',0,1.25,0,0);
    INSERT INTO ZFOREXQUOTE VALUES(2,'NZD','USD',0,0.65,0,0);
"""
if sys.argv[1] == 'navigation':
    changes += """
    UPDATE ZACCOUNT SET ZTYPENAME='RETIREMENTROTHIRA' WHERE Z_PK=3;
    UPDATE ZACCOUNT SET ZTYPENAME='RETIREMENTIRA' WHERE Z_PK=2;
    UPDATE ZTAG SET ZINTERNALNAME='Transfer' WHERE Z_PK=5;
    UPDATE ZTRANSACTION SET ZENTEREDDATE=172800 WHERE Z_PK=102;
    """
if sys.argv[1] == 'same':
    changes += OPENINGS + "UPDATE ZTRANSACTION SET ZACCOUNT=1 WHERE Z_PK=102;"
if sys.argv[1] == 'checks':
    changes += OPENINGS + """
    UPDATE ZTRANSACTION SET ZAMOUNT=-50000 WHERE Z_PK=110;
    UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=-50000 WHERE Z_PK=11;
    UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZTRANSFER='Compte été' WHERE Z_PK=5;
    INSERT INTO ZTRANSACTION (Z_PK,Z_ENT,ZACCOUNT,ZENTEREDDATE,ZAMOUNT,ZNOTE)
        VALUES (113,40,2,0,50,'Hidden reference'), (109,40,1,-60,-20,'Ordinary purchase');
    INSERT INTO ZCASHFLOWTRANSACTIONENTRY (Z_PK,ZPARENT,ZAMOUNT,ZTRANSFER,ZCATEGORYTAG)
        VALUES (13,113,50,'Compte été',NULL), (14,109,-20,NULL,6);
    """
if sys.argv[1] == 'running':
    changes += BASIC + WEEKEND + """
    INSERT INTO ZTRANSACTION (Z_PK,Z_ENT,ZACCOUNT,ZENTEREDDATE,ZAMOUNT)
      VALUES(113,40,3,1814400,1),(114,40,1,86400,NULL),(115,40,3,1900800,-10123456.78);
    """
if sys.argv[1] == 'large':
    changes += """
    WITH RECURSIVE seq(n) AS (VALUES(1000) UNION ALL SELECT n+1 FROM seq WHERE n<40999)
    INSERT INTO ZTRANSACTION (Z_PK,Z_ENT,ZACCOUNT,ZENTEREDDATE,ZAMOUNT,ZNOTE,ZUSERPAYEE)
    SELECT n,40,1,86400*(n%9000),-(n%5000)/100.0,'Journey '||n,8 FROM seq;
    INSERT INTO ZCASHFLOWTRANSACTIONENTRY (Z_PK,ZPARENT,ZAMOUNT,ZCATEGORYTAG)
    SELECT Z_PK,Z_PK,ZAMOUNT,6 FROM ZTRANSACTION WHERE Z_PK>=1000;
    """
if sys.argv[1] in ('native', 'blank', 'edits','market','cached','history','reviews','v3','statements'):
    import signal
    signal.signal(signal.SIGTERM, lambda *_:sys.exit())
    with TemporaryDirectory() as folder:
        path = Path(folder) / 'register.q2'
        if sys.argv[1] == 'blank':
            native.create(path)
        else:
            src = Path(folder) / 'sample.quickenbackup'
            if sys.argv[1] == 'history':
                changes += BASIC + WEEKEND + """
                UPDATE ZFOREXQUOTE SET ZQUOTEDATE=86400 WHERE Z_PK=1;
                INSERT INTO ZFOREXQUOTE VALUES(3,'EUR','USD',950400,2,0,0);
                """
            if sys.argv[1] == 'market':
                changes += BASIC + """
                INSERT INTO ZSECURITYQUOTE (Z_PK,ZSECURITY,ZQUOTEDATE,ZCLOSINGPRICE)
                    VALUES (31,18,86400,920.5),(32,18,259200,962);
                INSERT INTO ZSECURITYSPLIT (Z_PK,ZSECURITY,ZSPLITDATE,ZNUMERATOR,ZDENOMINATOR)
                    VALUES (80,18,172800,2,1);
                """
            if sys.argv[1] == 'v3':
                native.VERSION = 3
            if sys.argv[1] == 'reviews':
                changes += DESTINATION + """
                UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZTRANSFER='Compte été' WHERE Z_PK=5;
                INSERT INTO ZTRANSACTION (Z_PK,Z_ENT,ZACCOUNT,ZENTEREDDATE,ZAMOUNT)
                    VALUES (120,40,2,172800,0);
                INSERT INTO ZCASHFLOWTRANSACTIONENTRY (Z_PK,ZPARENT,ZAMOUNT,ZTRANSFER)
                    VALUES (20,120,0,'Unknown account');
                """
            if sys.argv[1] in ('edits','cached'):
                changes += DESTINATION + "UPDATE ZTRANSACTION SET ZENTEREDDATE=172800 WHERE Z_PK=103;"
            if sys.argv[1] == 'cached':
                changes += "UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZTRANSFER='Compte été' WHERE Z_PK=5;"
            src.write_bytes(sample(changes + EVIDENCE).getvalue())
            native.import_file(src, path)
            src.unlink()
        if sys.argv[1] == 'native':
            refs = Path(folder) / 'refs.csv'
            refs.write_text(HEADER + '2000-12-31,1,,cash,EUR,30,2\\n')
            data = load(path, refs)
        else:
            data = load(path)
        with RegisterServer(data,path) as httpd:
            print(httpd.url)
            httpd.serve_forever()
else:
    obs = []
    with open_backup(sample(changes + EVIDENCE), observations=obs) as db:
        data = snapshot(db, obs)
with RegisterServer(None if sys.argv[1]=='empty' else data) as httpd:
    print(httpd.url)
    httpd.serve_forever()
`, mode], {stdio: ['ignore', 'pipe', 'inherit']});
    const [url] = await Promise.race([
        once(child.stdout, 'data'),
        once(child, 'exit').then(() => { throw new Error('Fixture server failed to start'); }),
    ]);
    return {child, url: url.toString().trim()};
}

async function testReload(browser) {
    const {child, url} = await serve('small');
    const context = await browser.newContext();
    context.setDefaultTimeout(5000);
    try {
        const page = await context.newPage();
        const clean = new URL('/', url).href;
        const register = page.locator('#register tbody');
        await page.addInitScript(() => {
            if (location.hash) sessionStorage.setItem('q2.token', 'stale');
        });
        await page.goto(url);
        await register.waitFor();
        assert.equal(page.url(), clean);
        await page.reload();
        await page.locator('#register tbody, #status:has-text("Could not load")').waitFor();
        assert.ok(await register.isVisible(), 'The register should survive reload');
        assert.equal(page.url(), clean);
        assert.equal(await page.locator('#register tbody tr').count(), 5);
        assert.deepEqual(await page.evaluate(() => Object.keys(sessionStorage)), ['q2.token']);
        assert.equal(await page.evaluate(() => localStorage.length), 0);
        assert.deepEqual(await context.cookies(), []);

        const other = await context.newPage();
        await other.goto(clean);
        await other.getByText(/Reopen the private launch link/).waitFor();
        assert.equal(await other.evaluate(() => sessionStorage.length), 0);

        await page.evaluate(() => sessionStorage.setItem('q2.token', 'expired'));
        await page.reload();
        await page.getByText(/Reopen the private launch link/).waitFor();
        assert.equal(await page.evaluate(() => sessionStorage.length), 0);

        const blocked = await context.newPage();
        await blocked.addInitScript(() => Object.defineProperty(window, 'sessionStorage', {
            get() { throw new DOMException('Storage disabled', 'SecurityError'); },
        }));
        await blocked.goto(url);
        await blocked.locator('#register tbody').waitFor();
        assert.equal(blocked.url(), clean);
        await blocked.reload();
        await blocked.getByText(/Reopen the private launch link/).waitFor();
        console.log('Passed reload');
    } finally {
        await context.close();
        child.kill();
    }
}

async function run(browser, mode) {
    const {child, url} = await serve(mode);
    const page = await browser.newPage({viewport: {width: 1340, height: 800}});
    page.setDefaultTimeout(5000);
    const errors = [];
    const requests = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => {
        if (message.type() === 'error') errors.push(message.text());
    });
    page.on('request', request => requests.push(request.url()));
    try {
        const start = Date.now();
        await page.goto(url);
        await page.waitForSelector(mode === 'empty' ? '#welcome' : '#register tbody');
        assert.equal(new URL(page.url()).hash, '');
        if (process.env.Q2_SCREENSHOTS) await page.screenshot({path: process.env.Q2_SCREENSHOTS + '/' + mode + '-main.png'});
        const search = page.locator('#query');
        const rows = page.locator('#register tbody tr');
        const button = name => page.getByRole('button', {name, exact:true});
        const key = value => page.keyboard.press(value);
        const currentId = () => page.locator('#register tr[aria-current=true] button').getAttribute('data-id');
        const focusedId = () => page.evaluate(() => document.activeElement.dataset.id);
        const posting = id => rows.filter({has:page.locator('button[data-id="' + id + '"]')});
        const balance = id => posting(id).locator('td[data-column=balance]');
        if (mode === 'statements') {
            const dialog = page.locator('#statement');
            const originalRows = await rows.count();
            const select = async text => {
                await button('Import').click();
                await page.locator('#statement-file').setInputFiles({
                    name:'sample.qfx',mimeType:'application/octet-stream',buffer:Buffer.from(text),
                });
                await dialog.waitFor();
            };
            const txn = (amount, name) => '<STMTTRN><DTPOSTED>20010101</DTPOSTED><TRNAMT>' +
                amount + '</TRNAMT><NAME>' + name + '</NAME></STMTTRN>';
            const file = '<OFX><STMTRS><CURDEF>EUR</CURDEF><BANKTRANLIST>' +
                txn('-0.30','Shop') + txn('-1.20','&lt;b&gt;Café&lt;/b&gt;') +
                '</BANKTRANLIST><LEDGERBAL><BALAMT>-23.5</BALAMT><DTASOF>20010102</DTASOF></LEDGERBAL></STMTRS></OFX>';
            await select('Bad file');
            await dialog.getByText(/CSV headers/).waitFor();
            await key('Escape');
            const inv = '<INVSTMTRS><CURDEF>USD</CURDEF><INVTRANLIST></INVTRANLIST>'+
                '<INVPOSLIST><POSMF><INVPOS><SECID><UNIQUEID>TEST</UNIQUEID></SECID>'+
                '<UNITS>42.2</UNITS><DTPRICEASOF>20010103</DTPRICEASOF></INVPOS></POSMF></INVPOSLIST></INVSTMTRS>';
            await select('<OFX>'+inv+inv+'</OFX>');
            await dialog.getByText(/Preview only/).waitFor();
            await dialog.getByText(/Reported holdings/).click();
            await dialog.getByText(/42.2 units/).waitFor();
            await page.selectOption('#statement-section','1');
            await page.waitForFunction(() => document.querySelector('#statement-section').disabled===false);
            assert.equal(await button('Review changes').count(),0);
            await button('Cancel').click();
            await select(file);
            await dialog.getByText('<b>Café</b>').waitFor();
            assert.equal(await page.inputValue('#statement-account'),'1');
            assert.equal(await dialog.locator('tbody b').count(),0);
            await page.selectOption('#statement-account','2');
            await dialog.getByText(/No candidate/).first().waitFor();
            await page.locator('#statement-account:enabled').waitFor();
            await key('Escape');
            assert.equal(await rows.count(),originalRows);
            await select(file);
            const review = button('Review changes');
            await review.waitFor();
            assert.ok(await review.isDisabled());
            assert.ok(await dialog.locator('td:nth-child(4) div').first().evaluate(el=>el.scrollWidth<=el.clientWidth));
            await dialog.getByText('2 entries').click();
            await dialog.getByText('−0.10',{exact:false}).first().waitFor();
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS+'/statement-preview.png'});
            await dialog.locator('tbody select').first().selectOption('1');
            await review.click();
            await dialog.getByText(/1 addition/).first().waitFor();
            await dialog.getByText(/Projected closing balance agrees/).waitFor();
            await button('Back').click();
            await review.click();
            await button('Confirm import').click();
            await dialog.getByText(/Import complete/).waitFor();
            await button('View in register').click();
            await page.locator('#register tbody').waitFor();
            await rows.getByText('<b>Café</b>').waitFor();
            await select(file);
            await dialog.getByText(/Already processed/).waitFor();
            assert.equal(await review.count(),0);
            await key('Escape');
        } else if (mode === 'running') {
            const heading = page.locator('th[data-column=balance]');
            const details = page.locator('#details');
            assert.equal(await heading.count(),1);
            assert.match(await balance(110).innerText(),/28\.10\s+USD/);
            assert.match(await balance(111).innerText(),/18\.92\s+USD/);
            assert.match(await balance(112).innerText(),/360\.95\s+USD/);
            assert.match(await balance(113).innerText(),/Stale/);
            assert.match(await balance(114).innerText(),/—/);
            await posting(114).click();
            assert.match(await details.innerText(),/Unknown cash/);
            await key('Escape');
            await posting(111).click();
            assert.match(await details.innerText(),/Balance\s+18\.92 USD/);
            assert.match(await details.innerText(),/Cash\s+−30\.25 USD/);
            assert.match(await details.innerText(),/close\s+2001-01-01/i);
            await key('k');
            assert.equal(await currentId(),'110');
            assert.match(await details.innerText(),/Balance\s+28\.10 USD/);
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS+'/running-detail.png'});
            await key('Escape');
            await heading.press('Enter');
            assert.equal(await heading.getAttribute('aria-sort'),'ascending');
            assert.equal(await rows.last().locator('button').getAttribute('data-id'),'112');
            // Simulate a new quote arriving while the user inspects a sorted row.
            await posting(110).click();
            const newQuote = () => page.route('**/market',async route => {
                const response = await route.fetch();
                const json = await response.json();
                Object.assign(json.running['110'],{value:['999','1'],rank:100});
                await route.fulfill({response,json});
            },{times:1});
            const rollover = async day=>{
                await page.clock.setFixedTime(new Date(2001,0,day,12));
                await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
            };
            await newQuote();
            await rollover(2);
            await details.getByText('999.00 USD').waitFor();
            assert.equal(await currentId(),'110');
            assert.equal(await rows.last().locator('button').getAttribute('data-id'),'110');
            await key('Escape');
            await rollover(3);
            await balance(110).filter({hasText:/28\.10/}).waitFor();
            assert.equal(await focusedId(),'110');
            await search.fill('No matching records expected');
            await page.getByText('No matching transactions').waitFor();
            await newQuote();
            await rollover(5);
            await page.locator('#groups [data-id="3"] .balance').filter({hasText:/360\.95/}).waitFor();
            await button('Clear').click();
            assert.equal(await rows.last().locator('button').getAttribute('data-id'),'110');
            await page.locator('th[data-column=payee]').click();
            await page.locator('#from').fill('2001-01-01');
            await search.fill('cat:split');
            assert.equal(await rows.count(),1);
            assert.match(await balance(103).innerText(),/−22\.30\s+EUR/);
            await posting(103).click();
            assert.match(await details.innerText(),/record ID/i);
            assert.match(await details.innerText(),/same.day/i);
            await key('Escape');
            await button('Clear').click();
            for (const width of [375,320]) {
                await page.setViewportSize({width,height:700});
                assert.match(await posting(103).innerText(),/Compte été/);
                assert.match(await balance(103).innerText(),/−22\.30\s+EUR/);
                assert.ok(await page.locator('#register table').evaluate(el => el.scrollWidth<=el.parentElement.clientWidth));
                assert.ok(await rows.evaluateAll(list=>list.every(row=>row.offsetHeight===55)));
                for (const cell of await posting(115).locator('td.numeric:not([data-column=date])').all()) {
                    assert.ok(await cell.evaluate(el=>el.scrollWidth<=el.clientWidth),'large amounts fit at '+width);
                }
            }
        } else if (mode === 'history') {
            const open = page.locator('#view-history'), dialog = page.locator('#account-history');
            const currency = page.locator('#history-currency'), day = page.locator('#history-day');
            const from = page.locator('#history-start'), end = page.locator('#history-end');
            const canvas = page.locator('#account-series');
            const shown = text => page.locator('#history-value').getByText(text).waitFor();
            const count = () => canvas.evaluate(el=>Chart.getChart(el)?.data.datasets[0].data.length);
            assert.equal(await open.isVisible(),false);
            await page.locator('#groups [data-id="3"] span').first().click();
            const calls = [];
            page.on('request', req => {
                if (req.url().endsWith('/market')) calls.push(req.postDataJSON());
            });
            await open.focus();
            const opened = Date.now();
            await key('Enter');
            await canvas.waitFor();
            assert.ok(await count()>9000);
            console.log('Daily account history',await count(),'days in',Date.now()-opened,'ms');
            assert.equal(calls.length,1);
            assert.equal(calls[0].action,'history');
            assert.equal(await currency.inputValue(),'USD');
            assert.deepEqual(await currency.locator('option').allTextContents(),['EUR','GBP','USD']);
            assert.equal(await from.inputValue(),'2001-01-01');
            assert.ok(await button('All').evaluate(el=>el.scrollHeight<=el.clientHeight));
            await shown(/345.67 USD/);
            assert.match(await dialog.innerText(),/Stale/);
            await end.fill('2001-01-12');
            await page.waitForFunction(()=>Chart.getChart('account-series')?.data.datasets[0].data.length===12);
            await currency.selectOption('EUR');
            await shown(/172.83 EUR/);
            assert.equal(await canvas.evaluate(el=>Chart.getChart(el).data.datasets[0].data[0].y),null);
            await day.fill('2001-01-07');
            await shown(/288.76 EUR/);
            assert.match(await page.locator('#history-notes').innerText(),/2001-01-05.*2001-01-02/);
            await canvas.focus();
            await key('ArrowLeft');
            assert.equal(await day.inputValue(),'2001-01-06');
            await key('Enter');
            await page.locator('#valuation').getByText(/Adjusted for split/).waitFor();
            assert.match(await page.locator('#value-lines').innerText(),/288.76 EUR.*0.8 EUR.*2001-01-02/);
            assert.equal(await page.locator('#value-date').inputValue(),'2001-01-06');
            await page.locator('#value-date').fill('2001-01-12');
            await page.locator('#valuation').getByText(/172.83 EUR.*0.5 EUR/).waitFor();
            await key('Escape');
            assert.equal(await page.evaluate(()=>document.activeElement.id),'account-series');
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS+'/history-split.png'});
            const xy = await canvas.evaluate(el=>{
                const {scales,chartArea}=Chart.getChart(el);
                return {x:scales.x.getPixelForValue(Date.parse('2001-01-04')),y:chartArea.top+20};
            });
            await canvas.click({position:xy});
            await page.locator('#valuation').getByText(/360.95 USD/).waitFor();
            assert.equal(await page.locator('#value-date').inputValue(),'2001-01-04');
            await key('Escape');
            const gap = await canvas.evaluate(el=>Chart.getChart(el).chartArea.left+2);
            await canvas.click({position:{x:gap,y:xy.y}});
            await page.locator('#valuation').getByText(/Missing FX.*EUR/).waitFor();
            assert.equal(await page.locator('#value-date').inputValue(),'2001-01-01');
            await key('Escape');
            await from.fill('2001-01-12');
            await shown(/172.83 EUR/);
            assert.equal(await count(),1);
            await from.fill('2001-01-14');
            await dialog.getByText(/end date precedes/).waitFor();
            await button('5Y').click();
            await canvas.waitFor();
            assert.ok([1827,1828].includes(await count()));
            let release;
            const blocked = new Promise(resolve=>{ release=resolve; });
            await page.route('**/market',async route=>{await blocked; await route.continue();},{times:1});
            const first = page.waitForRequest('**/market');
            await button('1Y').click();
            const pending = await first;
            assert.match(pending.postDataJSON().start,/^\d{4}-\d\d-\d\d$/);
            await button('All').click();
            await canvas.waitFor();
            release();
            assert.ok(await count()>9000);
            await button('1Y').click();
            await canvas.waitFor();
            assert.ok([366,367].includes(await count()));
            await page.setViewportSize({width:375,height:710});
            assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth));
            await page.waitForFunction(()=>Chart.getChart('account-series').width<375);
            assert.ok(await canvas.evaluate(async el=>{
                await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
                const dot = document.querySelector('#history-marker i').getBoundingClientRect();
                const point = Chart.getChart(el).getDatasetMeta(0).data.at(-1);
                return Math.abs(dot.top+dot.height/2-el.getBoundingClientRect().top-point.y)<2;
            }));
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS+'/history-small.png'});
            await key('Escape');
            assert.equal(await page.evaluate(()=>document.activeElement.id),'view-history');
            assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),375);
            await open.click();
            await shown(/172.83 EUR/);
            assert.equal(await currency.inputValue(),'EUR');
            await currency.selectOption('GBP');
            await dialog.getByText(/Missing FX/).first().waitFor();
            await button('View balance').click();
            await page.locator('#valuation').getByText(/345.67 USD/).waitFor();
            assert.match(await page.locator('#value-lines').innerText(),/Missing FX.*GBP/);
            await key('Escape');
            await key('Escape');
            await page.locator('#show').click();
            await page.locator('#inactive').check();
            await page.locator('#groups [data-id="4"] span').first().click();
            await open.click();
            await dialog.getByText(/No dated activity/).waitFor();
            assert.equal(await canvas.isVisible(),false);
            assert.equal(await page.locator('#history-guide').isVisible(),false);
            assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth));
        } else if (mode === 'market') {
            assert.match(await balance(5).innerText(),/−0\.25/);
            assert.equal(await page.locator('#balance-mode').count(),0);
            assert.match(await page.locator('#groups [data-id="3"] .balance').innerText(),/−0\.25/);
            assert.match(await page.locator('#grand').innerText(),/−0\.25 USD/);
            await button('Market data').click();
            await page.locator('#instrument').selectOption('1');
            await page.locator('#equity summary').click();
            await page.locator('#feed-symbol').fill('TEST.US');
            await page.locator('#feed-isin').fill('US0000000001');
            await button('Enable listing').click();
            await page.locator('#market-last').getByText(/257.234567890123456 USD/).waitFor();
            await button('Pause listing').click();
            await button('Resume listing').waitFor();
            await page.locator('#equity summary').click();
            await page.locator('#inventory summary').click();
            await page.locator('#listed button').filter({hasText:'Also Test'}).click();
            await page.locator('#market-last').getByText(/962 CAD/).waitFor();
            await page.locator('#plot canvas').waitFor();
            assert.equal(await page.evaluate(() => Chart.getChart('series').data.datasets[0].data.length),3);
            const chartFirst = () => page.evaluate(()=>Chart.getChart('series')?.data.datasets[0].data[0].y);
            assert.equal(await chartFirst(),477);
            await page.getByText(/2 for 1 · 2001-01-03/).waitFor();
            await page.locator('#adjust-splits').uncheck();
            await page.waitForFunction(()=>Chart.getChart('series')?.data.datasets[0].data[0].y===954);
            await page.locator('#market-from').fill('2001-01-02');
            await page.locator('#quote-count').getByText(/2 observations/).waitFor();
            await page.locator('#quote-count').click();
            await page.getByText('920.5', {exact:true}).waitFor();
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS + '/prices.png'});
            await page.locator('#manual summary').click();
            await page.locator('#price-day').fill('2001-01-04');
            await page.locator('#price').fill('300.123');
            await button('Save price').click();
            await page.locator('#market-last').getByText(/300.123 CAD/).waitFor();
            await page.locator('#quotes').getByText(/Quicken.*962/).waitFor();
            await button('Remove override').click();
            await page.locator('#market-last').getByText(/962 CAD/).waitFor();
            await page.locator('#watch summary').click();
            await page.locator('#watch-name').fill('Example');
            await page.locator('#watch-ticker').fill('GOOG');
            await page.locator('#watch-currency').fill('USD');
            await button('Add security').click();
            await page.locator('#market-note').getByText(/1 GOOG in USD/).waitFor();
            await page.locator('#market-kind').selectOption('fx');
            await page.locator('#fx-base').selectOption('EUR');
            await page.locator('#fx-target').selectOption('USD');
            await page.locator('#market-last').getByText(/1.25 USD/).waitFor();
            await button('Invert pair').click();
            await page.locator('#market-last').getByText(/0.8 EUR/).waitFor();
            await page.locator('#history summary').click();
            await button('Enable ECB history').click();
            await page.locator('#market-last').getByText(/0.59880239/).waitFor();
            await button('Pause updates').click();
            await button('Enable ECB history').waitFor();
            await page.setViewportSize({width:375,height:710});
            assert.ok(await page.locator('#market').evaluate(el => el.scrollWidth <= el.clientWidth));
            await key('Escape');
            await page.setViewportSize({width:1340,height:800});
            await page.locator('#grand').getByText('Stale').waitFor();
            await page.locator('#groups [data-id="3"] .balance').click();
            await page.locator('#valuation').getByText(/257.234567890123456 USD/).waitFor();
            await page.locator('#value-date').fill('2001-01-01');
            await page.locator('#valuation').getByText(/−0.25 USD/).waitFor();
            await button('Price history').click();
            await page.locator('#manual summary').click();
            await page.locator('#price-day').fill('2001-01-01');
            await page.locator('#price').fill('250');
            await button('Save price').click();
            await page.locator('#quote-count').waitFor();
            await page.waitForFunction(()=>document.querySelector('#quote-rows').textContent.includes('250'));
            await balance(5).filter({hasText:/−4\.39/}).waitFor();
            await key('Escape');
            await page.locator('#valuation').getByText(/250 USD/).waitFor();
            await button('Review movements').click();
            assert.equal(await page.locator('#as-of').inputValue(),'2001-01-01');
            assert.ok(await page.locator('#results details[open] details[open]').count());
            await key('Escape');
            await page.clock.setFixedTime(new Date(2001,0,1,12,0,0));
            await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
            await page.locator('#groups [data-id="3"] .balance').filter({hasText:/−4.39/}).waitFor();
        } else if (mode === 'v3') {
            await posting(4).click();
            assert.match(await page.locator('#details').innerText(),/q2 upgrade/);
            assert.equal(await button('Mark reviewed').count(),0);
            await button('Find transfer').first().click();
            await button('Link transfer').waitFor();
        } else if (mode === 'reviews') {
            const details = page.locator('#details');
            const check = name => details.locator('.check').filter({hasText:name});
            const item = text => details.locator('section').filter({hasText:text});
            const count = async () => Number(await page.locator('#issues').textContent());
            const before = await count(), amount = await balance(4).innerText();
            await page.locator('#checks').click();
            await check('Unrecognized transfer references').click();
            assert.equal(await button('Mark reviewed').count(),2);
            assert.equal(await item('Unknown account').getByText('Find transfer').count(),0);
            await item('Unknown account').getByText('Mark reviewed').click();
            await item('Unknown account').waitFor({state:'detached'});
            assert.equal(await count(),before-1);
            await button('Find transfer').click();
            await page.locator('#target-name').fill('Savings');
            await page.getByText(/No eligible entries/).waitFor();
            await page.locator('#transfer-editor').getByText('Mark reviewed',{exact:true}).click();
            await details.getByText('No remaining items.').waitFor();
            assert.equal(await count(),before-2);
            await button('Back').click();
            assert.equal(await check('Unrecognized transfer references').locator('.attention').count(),0);
            await check('Reviewed transfers').click();
            assert.equal(await button('Reopen').count(),2);
            await item('−3.00 EUR').locator('button').first().click();
            assert.equal(await button('Reopen').count(),1);
            assert.equal(await button('Find transfer').count(),1);
            assert.equal(await button('Mark reviewed').count(),1);
            await button('Mark reviewed').click();
            await button('Reopen').nth(1).waitFor();
            assert.equal(await button('Find transfer').count(),0);
            assert.equal(await count(),before-3);
            await page.reload();
            await balance(4).waitFor();
            assert.equal(await balance(4).innerText(),amount);
            assert.equal(await count(),before-3);
            await page.locator('#checks').click();
            await check('Reviewed transfers').click();
            await page.setViewportSize({width:375,height:700});
            assert.equal(await button('Reopen').count(),3);
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS+'/reviewed.png'});
            await item('Unknown account').getByText('Reopen').click();
            await item('Unknown account').waitFor({state:'detached'});
            await key('Escape');
            await check('Unrecognized transfer references').click();
            assert.match(await details.innerText(),/Unknown account/);
            await button('Close').click();
            await posting(4).click();
            await item('Unresolved reference').getByText('Reopen').click();
            await button('Mark reviewed').waitFor();
            assert.equal(await count(),before-1);
            await item('No linked transaction').getByText('Reopen').click();
            await button('Reopen').waitFor({state:'detached'});
            assert.equal(await count(),before);
            await item('No linked transaction').getByText('Find transfer').click();
            await page.locator('#match-info').getByText(/same account/).waitFor();
            await page.locator('#target-name').fill('Savings');
            await page.locator('#candidates input').first().check();
            await button('Link transfer').click();
            await button('Unlink transfer').waitFor();
            assert.equal(await button('Mark reviewed').count(),1);
            assert.equal(await count(),before-1);
        } else if (mode === 'cached') {
            await button('Market data').click();
            await page.locator('#history summary').click();
            await button('Enable ECB history').click();
            await page.locator('#coverage').getByText(/USD.*2001-01-03/).waitFor();
            await key('Escape');
            await page.locator('#groups [data-id="1"]').click();
            await page.locator('tbody button[data-id="4"]').click();
            await page.locator('#details section').filter({hasText:'Unresolved'}).getByText('Find transfer').click();
            await page.locator('#target-name').fill('Invest');
            await page.locator('#match-info').getByText(/5.0100 USD.*ECB.*2001-01-03/).waitFor();
            assert.ok(!await button('Look up ECB rate').isVisible());
            assert.ok(!requests.some(x=>x.endsWith('/settings')));
            await button('Close transfer search').click();
            await button('Close').click();
            const before = Number(await page.locator('#issues').textContent());
            await page.locator('#checks').click();
            await page.locator('#details .check').filter({hasText:'Account named, no linked transaction'}).click();
            assert.match(await page.locator('#details section').innerText(),/−4.00 EUR/);
            await button('Find transfer').click();
            await page.locator('#transfer-editor').waitFor();
            assert.equal(await page.locator('#target-account').evaluate(el=>el.selectedIndex),0);
            assert.match(await page.locator('#match-info').innerText(),/same account/);
            await page.locator('#target-name').fill('Savings');
            await page.locator('#candidates input').first().check();
            await button('Link transfer').click();
            await page.locator('#details').getByText('No remaining items.').waitFor();
            assert.equal(Number(await page.locator('#issues').textContent()),before-1);
            await button('Back').click();
            await page.locator('#details .check').filter({hasText:'Unrecognized transfer references'}).click();
            await button('Find transfer').click();
            await page.locator('#transfer-editor').waitFor();
            assert.match(await page.locator('#transfer-origin').innerText(),/−3.00 EUR/);
        } else if (mode === 'edits') {
            const choices = () => page.locator('#reporting option').allTextContents();
            const accountCurrencies = ['By currency','EUR','GBP','USD'];
            assert.deepEqual(await choices(),accountCurrencies);
            await page.locator('#groups [data-id="1"]').click();
            await button('Account settings').click();
            await page.locator('#account-name').fill('Main <b>account</b>');
            await page.locator('#account-group').selectOption({label:'New group…'});
            await page.locator('#new-group').fill('Household');
            await page.setViewportSize({width:375,height:700});
            assert.ok(await page.locator('#account-editor').evaluate(el => el.scrollWidth <= el.clientWidth));
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS + '/settings.png'});
            await page.setViewportSize({width:1340,height:800});
            await button('Save').click();
            await page.locator('#title').getByText('Main <b>account</b>').waitFor();
            assert.equal(await page.locator('#title b').count(),0);
            await page.locator('.disclosure').filter({hasText:'Household'}).waitFor();
            assert.equal(await page.locator('.disclosure').filter({hasText:'Checking'}).count(),0);
            await search.fill('ac:main');
            assert.equal(await rows.count(),3);
            await search.clear();
            await button('Account settings').click();
            await button('Use defaults').click();
            await button('Cancel').click();
            assert.match(await page.locator('#title').innerText(),/Main/);
            await button('Account settings').click();
            await button('Use defaults').click();
            await button('Save').click();
            await page.locator('#title').getByText('Compte été').waitFor();
            await button('Totals settings').click();
            await page.locator('#reporting').selectOption('USD');
            await button('Refresh ECB rates').click();
            await page.getByText(/ECB · 2025-02-21/).waitFor();
            assert.deepEqual(await choices(),accountCurrencies);
            await key('Escape');
            assert.match(await page.locator('#grand').innerText(),/2025-02-21/);
            await page.locator('tbody button[data-id="4"]').click();
            const split = page.locator('#details section').filter({hasText:'No linked transaction'});
            await split.getByText('Find transfer').click();
            await page.locator('#transfer-editor').waitFor();
            assert.equal(await page.locator('#target-account').inputValue(),'2');
            assert.equal(await page.locator('#candidates input').count(),2);
            await page.setViewportSize({width:375,height:700});
            assert.ok(await page.locator('#transfer-editor').evaluate(el => el.scrollWidth <= el.clientWidth));
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS + '/finder.png'});
            await page.setViewportSize({width:1340,height:800});
            assert.ok(await button('Link transfer').isDisabled());
            await page.locator('#candidates input').first().check();
            await button('Link transfer').click();
            await button('View transfer').click();
            await page.locator('#details').getByText('Savings',{exact:true}).first().waitFor();
            await button('Back').click();
            await button('Unlink transfer').click();
            await button('Confirm unlink').click();
            await split.waitFor();
            await page.locator('#details section').filter({hasText:'Unresolved'}).getByText('Find transfer').click();
            await page.locator('#target-name').fill('Invest');
            assert.equal(await page.locator('#target-account').inputValue(),'3');
            assert.ok(await page.locator('#tolerance').isDisabled());
            assert.equal(await page.locator('#candidates input').count(),1);
            await button('Look up ECB rate').click();
            await page.locator('#match-info').getByText(/5.0100 USD.*ECB.*2001-01-03/).waitFor();
            assert.ok(await page.locator('#tolerance').isEnabled());
            assert.equal(await page.locator('#candidates input').count(),1);
            await page.locator('#candidates input').first().check();
            await button('Link transfer').click();
            await button('Go to transfer').click();
            assert.equal(await focusedId(),'9');
            await page.evaluate(() => sessionStorage.setItem('q2.currency', JSON.stringify('JPY')));
            await page.reload();
            await page.locator('tbody button[data-id="9"]').click();
            assert.deepEqual(await choices(),accountCurrencies);
            assert.equal(await page.locator('#reporting').inputValue(),'');
            assert.match(await page.locator('#grand').innerText(),/EUR/);
            assert.match(await page.locator('#grand').innerText(),/USD/);
            await button('Unlink transfer').waitFor();
            await button('Go to transfer').click();
            assert.equal(await focusedId(),'4');
            await key('Enter');
            await button('Unlink transfer').click();
            await button('Confirm unlink').click();
            await page.locator('#details section').filter({hasText:'Unresolved'}).getByText('Find transfer').click();
            await page.locator('#target-name').fill('Invest');
            assert.match(await page.locator('#match-info').innerText(), /5.0100 USD.*2001-01-03/);
            assert.equal(await page.locator('#lookup-rate').isVisible(),false);
            assert.equal(requests.filter(x => x.endsWith('/settings')).length, 8);
        } else if (mode === 'checks') {
            const details = page.locator('#details');
            await posting(109).click();
            assert.match(await details.innerText(),/Travel/);
            assert.equal(await button('Find transfer').count(),0);
            await key('Escape');
            assert.equal(await posting(110).locator('td[data-column=category]').innerText(),'Opening balance');
            await posting(110).click();
            assert.match(await details.innerText(),/Opening balance\s+−50,000.00/);
            assert.doesNotMatch(await details.innerText(),/No linked transaction|Find transfer|Mark reviewed/);
            await key('Escape');
            await search.fill('cat:opening');
            assert.equal(await rows.count(),2);
            await search.clear();
            await page.locator('#checks').click();
            assert.match(await details.innerText(),/Transfer references/i);
            const group = details.locator('.check').filter({hasText:'Account named, no linked transaction'});
            assert.equal(await group.locator('.attention').innerText(),'2');
            await group.click();
            assert.match(await details.innerText(),/same account/);
            await page.setViewportSize({width:375,height:440});
            await details.evaluate(el=>{el.scrollTop=80;});
            await details.locator('section').first().locator('button').first().click();
            assert.equal(await currentId(),'103');
            assert.match(await details.innerText(),/Account named, no linked transaction/);
            await key('ArrowDown');
            assert.match(await details.innerText(),/Hidden reference/);
            assert.equal(await page.locator('#register tr[aria-current=true]').count(),0);
            await key('k');
            assert.match(await details.innerText(),/Hidden reference/);
            await key('i');
            assert.equal(await currentId(),'103');
            await key('ArrowUp');
            assert.equal(await currentId(),'103');
            await key('End');
            assert.match(await details.innerText(),/Hidden reference/);
            await key('PageUp');
            assert.equal(await currentId(),'103');
            await key('Escape');
            assert.equal(await details.locator('section').count(),2);
            assert.equal(await details.evaluate(el=>el.scrollTop),80);
            await button('Close').click();
            await button('Compare balances').click();
            assert.match(await page.locator('#reconciliation').innerText(),/cash.*units/i);
        } else if (mode === 'same') {
            await page.locator('#register button[data-id="110"]').click();
            await page.locator('#details section').getByText('Opening balance',{exact:true}).waitFor();
            assert.doesNotMatch(await page.locator('#details').innerText(),/No linked transaction|Find transfer/);
            await button('Close').click();
            await page.locator('#checks').click();
            for (const name of ['Account named, no linked transaction','Unrecognized transfer references']) {
                const line = page.locator('#details .check').filter({hasText:name});
                assert.equal(await line.locator('.attention').innerText(),'1');
            }
            await page.getByText('Transfers within one account').click();
            await page.locator('#details button').first().click();
            const source = await currentId();
            await button('Go to transfer').click();
            assert.equal(await focusedId(), source === '101' ? '102' : '101');
            await button('Back to source').click();
            assert.equal(await currentId(),source);
            await button('Back').click();
            await page.getByText('Transfers within one account').waitFor();
            await button('Close').click();
        } else if (mode === 'navigation') {
            const group = page.locator('button[aria-expanded]').filter({hasText:'Retirement accounts'});
            await group.click();
            assert.equal(await group.getAttribute('aria-expanded'), 'false');
            await key('a');
            await key('k');
            assert.equal(await focusedId(), '1');
            await key('k');
            assert.equal(await focusedId(), '1');
            await key('Enter');
            await button('Account settings').click();
            await page.getByText(/To edit a copy/).waitFor();
            assert.equal(await page.locator('#save-account').isVisible(),false);
            await key('Escape');
            await page.locator('tbody button[data-id="100"]').click();
            assert.equal(await page.getByText(/Category only/).count(), 2);
            await key('Escape');
            await page.locator('tbody button[data-id="103"]').click();
            await page.getByText(/No linked transaction/).waitFor();
            await page.getByText(/Unresolved/).waitFor();
            await key('Escape');
            await search.fill('ac:compte');
            await page.locator('#to').fill('2001-01-01');
            await page.locator('tbody button[data-id="101"]').click();
            await button('Go to transfer').click();
            assert.equal(await focusedId(), '102');
            assert.equal(await page.locator('#title').innerText(), 'Savings');
            assert.equal(await search.inputValue(), '');
            assert.equal(await group.getAttribute('aria-expanded'), 'true');
            assert.ok(await page.locator('#closed').isChecked());
            await key('Enter');
            assert.equal(await currentId(), '102');
            await key('Escape');
            await page.locator('th[data-column="amount"]').click();
            await button('Back to source').click();
            assert.equal(await focusedId(), '101');
            assert.equal(await group.getAttribute('aria-expanded'), 'false');
            assert.equal(await page.locator('#to').inputValue(), '2001-01-01');
            assert.equal(await search.inputValue(), 'ac:compte');
            assert.equal(await page.locator('#closed').isChecked(), false);
            assert.equal(await page.locator('th[data-column=date]').getAttribute('aria-sort'), 'descending');
            await group.focus();
            await key('ArrowRight');
            await page.locator('#groups [data-id="3"]').click();
            await group.click();
            await key('a');
            assert.equal(await focusedId(), '3');
        } else if (mode === 'blank') {
            await page.getByText('No matching transactions').waitFor();
            await key('t');
            await key('k');
            await key('Enter');
            assert.equal(await page.locator('#panel').isVisible(), false);
            await button('Compare balances').click();
            await page.locator('#as-of').fill('2001-01-01');
            await page.getByText('Accounts · 0', {exact:true}).waitFor();
        } else if (mode === 'native') {
            assert.equal(await rows.count(), 5);
            await search.fill('Station ticket');
            assert.equal(await rows.count(), 1);
            await button('Compare balances').click();
            const option = page.locator('#reference-date option[value="2000-12-31"]');
            assert.match(await option.textContent(), /1 difference/);
            await page.locator('#reference-date').selectOption('2000-12-31');
            await page.locator('#reconciliation .difference > summary').click();
            await page.getByText(/Difference −30.30/).waitFor();
            await page.locator('#reference-date').selectOption('2001-01-01');
            await page.locator('#reconciliation .exact > summary').first().click();
            await page.locator('#reconciliation .exact details summary').first().click();
            await page.locator('#reconciliation .exact button[data-transaction]').first().click();
            await page.locator('#panel').getByText('Lot #1', {exact:true}).waitFor();
            await page.keyboard.press('Escape');
            await button('Close balance comparison').click();
            assert.equal(await rows.count(), 1);
            await page.setViewportSize({width:375, height:760});
            await button('Compare balances').click();
            assert(await page.locator('#results').evaluate(el => el.scrollWidth <= el.clientWidth));
        } else if (mode === 'keyboard') {
            const focus = selector => page.locator(selector).evaluate(el => el === document.activeElement);
            const help = page.locator('#help');
            await key('?');
            assert.ok(await help.isVisible());
            assert.match(await help.innerText(), /cat:split/);
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS + '/help.png'});
            await key('Escape');
            await key('a');
            assert.ok(await focus('#all'));
            await key('ArrowDown');
            assert.equal(await focusedId(), '3');
            const outline = () => page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle);
            assert.equal(await outline(), 'solid');
            await key('k');
            assert.equal(await focusedId(), '1');
            assert.equal(await rows.count(), 5);
            await key('Enter');
            assert.equal(await rows.count(), 3);
            assert.equal(await focusedId(), '103');
            await key('Escape');
            assert.ok(await focus('#groups button[aria-pressed=true]'));
            await key('i');
            await key('ArrowUp');
            await key('Enter');
            assert.equal(await rows.count(), 5);
            await key('k');
            assert.equal(await outline(), 'none');
            assert.notEqual(await page.locator('tbody tr:focus-within').evaluate(
                row => getComputedStyle(row).backgroundColor), 'rgba(0, 0, 0, 0)');
            await key('Enter');
            assert.equal(await currentId(), '104');
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS + '/highlight.png'});
            await key('?');
            assert.ok(await help.isVisible());
            await key('k');
            await key('Escape');
            assert.equal(await currentId(), '104');
            await key('Escape');
            await key('a');
            await key('t');
            assert.equal(await focusedId(), '104');
            await key('/');
            assert.ok(await focus('#query'));
            await page.keyboard.type('a tik?/');
            await key('Backspace');
            assert.equal(await search.inputValue(), 'a tik?');
            assert.equal(await help.isVisible(), false);
            await search.fill('cat:split');
            await key('Escape');
            assert.equal(await search.inputValue(), 'cat:split');
            assert.equal(await focusedId(), '103');
            await page.locator('#from').fill('2001-01-01');
            await page.locator('#to').fill('2001-02-01');
            await search.focus();
            await key('Enter');
            assert.equal(await rows.count(), 1);
            await key('Backspace');
            for (const input of ['#query', '#from', '#to']) assert.equal(await page.locator(input).inputValue(), '');
            assert.equal(await rows.count(), 5);
            await page.setViewportSize({width:375, height:760});
            await key('a');
            assert.ok(await focus('#all'));
            await key('k');
            await key('Enter');
            assert.equal(await rows.count(), 2);
            assert.equal(await focusedId(), '105');
            await key('a');
            await key('Escape');
            assert.equal(await page.locator('#accounts').isVisible(), false);
            await button('Keyboard and search help').click();
            assert.ok(await help.isVisible());
            assert.ok(await help.evaluate(el => el.scrollWidth <= el.clientWidth));
        } else if (mode === 'large') {
            const loaded = Date.now() - start;
            const scroller = page.locator('.sortable-table-wrapper');
            const rowAt = index => page.locator('tbody tr[data-index="' + index + '"]');
            const top = () => scroller.evaluate(el => el.scrollTop);
            assert.equal(await page.locator('.sortable-table-pagination').count(), 0);
            const count = await rows.count();
            assert.ok(count >= 10 && count < 100);
            await key('End');
            await page.locator('tbody button[data-id="101"]').click();
            await button('Go to transfer').click();
            assert.equal(await focusedId(),'102');
            await button('Back to source').click();
            assert.equal(await focusedId(),'101');
            await key('Home');
            assert.equal(await page.locator('#register table').getAttribute('aria-rowcount'), '40006');
            await scroller.evaluate(el => { el.scrollTop = 300; });
            await rows.nth(8).click();
            assert.equal(await currentId(), await rows.nth(8).locator('button').getAttribute('data-id'));
            await button('Close').click();
            assert.equal(await scroller.evaluate(el => el.scrollTop), 300);
            await page.locator('#checks').click();
            await page.getByText('Unknown investment action', {exact:true}).click();
            await page.locator('#details').getByText('Action 999', {exact:true}).click();
            assert.equal(await currentId(), '105');
            await button('Close').click();
            assert.equal(await top(), 300);
            await scroller.hover();
            await page.mouse.wheel(0, 2600);
            await rowAt(49).waitFor();
            assert.ok(await top() > 2500);
            await rowAt(49).click();
            const last = await currentId();
            await key('ArrowDown');
            const next = await currentId();
            assert.notEqual(next, last);
            assert.equal(next, await rowAt(50).locator('button').getAttribute('data-id'));
            await key('i');
            assert.equal(await currentId(), last);
            await key('k');
            await key('PageDown');
            assert.notEqual(await currentId(), next);
            await key('PageUp');
            assert.equal(await currentId(), next);
            await key('Escape');
            assert.equal(await focusedId(), next);
            await key('ArrowUp');
            assert.equal(await focusedId(), last);
            await key('ArrowDown');
            assert.equal(await focusedId(), next);
            for (let i = 0; i < 30; i++) await key('k');
            assert.equal(await focusedId(), await rowAt(80).locator('button').getAttribute('data-id'));
            await key('PageDown');
            assert.notEqual(await focusedId(), await rowAt(80).locator('button').getAttribute('data-id'));
            await key('PageUp');
            assert.equal(await focusedId(), await rowAt(80).locator('button').getAttribute('data-id'));
            await key('Enter');
            const pinned = await currentId();
            await page.setViewportSize({width:1000, height:520});
            await page.waitForFunction(() => {
                const row = document.querySelector('tbody tr[aria-current=true]').getBoundingClientRect();
                const area = document.querySelector('.sortable-table-wrapper').getBoundingClientRect();
                return row.bottom <= area.bottom && row.top >= document.querySelector('th').getBoundingClientRect().bottom;
            });
            assert.equal(await currentId(), pinned);
            await key('Escape');
            assert.equal(await focusedId(), pinned);
            await scroller.evaluate(el => { el.scrollTop = el.scrollHeight; });
            await rowAt(40004).waitFor();
            assert.match(await rowAt(40004).locator('td[data-column=balance]').innerText(),/−0\.30/);
            assert.ok(await rows.count() < 100);
            await rowAt(40004).click();
            const final = await currentId();
            await key('ArrowDown');
            assert.equal(await currentId(), final);
            await key('Escape');
            assert.equal(await focusedId(), final);
            await key('Home');
            await rowAt(0).waitFor();
            assert.equal(await focusedId(), await rowAt(0).locator('button').getAttribute('data-id'));
            await key('End');
            assert.equal(await focusedId(), final);
            await page.setViewportSize({width:375, height:700});
            await page.waitForFunction(() => {
                const last = document.querySelector('tbody tr:last-child');
                return last.dataset.index === '40004' && Math.abs(last.getBoundingClientRect().bottom -
                    document.querySelector('.sortable-table-wrapper').getBoundingClientRect().bottom) < 1;
            });
            await page.locator('th[data-column="amount"]').click();
            assert.equal(await top(), 0);
            assert.equal(await rowAt(0).getAttribute('aria-rowindex'), '2');
            await page.setViewportSize({width:1340, height:800});
            const filteredAt = Date.now();
            await search.fill('Journey 40999');
            await page.waitForFunction(() => document.querySelectorAll('tbody tr').length === 1);
            const ms = Date.now() - filteredAt;
            assert.equal(await scroller.evaluate(el => el.scrollHeight > el.clientHeight), false);
            await search.fill('no such transaction anywhere');
            await page.getByText('No matching transactions').waitFor();
            await search.fill('Journey');
            await key('Enter');
            await key('End');
            assert.equal(await focusedId(), await rowAt(39999).locator('button').getAttribute('data-id'));
            await key('PageUp');
            await key('PageDown');
            assert.equal(await focusedId(), await rowAt(39999).locator('button').getAttribute('data-id'));
            const cdp = await page.context().newCDPSession(page);
            const heap = await cdp.send('Runtime.getHeapUsage');
            console.log('40,006 rows', {loaded, filterMs:ms, heapUsedMB:Math.round(heap.usedSize/1e6)});
        } else if (mode === 'small') {
            assert.equal(await rows.count(), 5);
            const grand = page.locator('#grand');
            assert.match(await grand.innerText(), /−22.30 EUR/);
            assert.match(await grand.innerText(), /Incomplete/);
            await button('Totals settings').click();
            await page.locator('#reporting').selectOption('USD');
            await page.getByText(/Quicken · 2001-01-01/).waitFor();
            await key('Escape');
            assert.match(await grand.innerText(), /−27.88 USD/);
            await page.locator('#closed').check();
            assert.match(await grand.innerText(), /−9.12 USD/);
            await page.locator('#closed').uncheck();
            const account = id => page.locator('#groups button[data-id="' + id + '"]');
            assert.match(await account(1).innerText(), /−22\.30\s+EUR/);
            assert.match(await account(3).innerText(), /—\s+Incomplete · USD/);
            assert.equal(await page.locator('tbody img').count(), 0);
            await page.locator('#to').fill('2000-12-31');
            assert.equal(await rows.count(), 1);
            assert.match(await account(1).innerText(), /−22\.30/);
            await button('Clear').click();
            await search.fill('cat:split');
            assert.equal(await rows.count(), 2);
            await rows.first().click();
            assert.equal(await currentId(), '103');
            await key('ArrowUp');
            assert.equal(await currentId(), '103');
            await key('k');
            assert.equal(await currentId(), '100');
            await page.locator('#details').getByText('Station ticket').waitFor();
            const splits = page.locator('#details section');
            assert.deepEqual(await splits.locator('dt:first-child').allTextContents(), ['Travel', 'Travel › Train']);
            assert.deepEqual(await splits.locator('dd:first-of-type').allTextContents(), ['−0.20', '−0.10']);
            await key('ArrowDown');
            assert.equal(await currentId(), '100');
            await key('Escape');
            assert.equal(await focusedId(), '100');
            await key('i');
            assert.equal(await focusedId(), '103');
            await search.fill('cat:split am:<1eur ac:compte d:<2001 pay:rail');
            assert.equal(await rows.count(), 1);
            await page.getByText('Station ticket').first().waitFor();
            await search.fill('date:2/30/2001');
            await page.locator('#query-error').waitFor();
            await button('Clear').click();
            assert.equal(await page.locator('#query-error').isVisible(), false);
            await page.locator('th[data-column="amount"]').press('Enter');
            assert.equal(await rows.first().locator('button').getAttribute('data-id'), '104');
            await page.locator('th[data-column="amount"]').click();
            assert.equal(await rows.first().locator('button').getAttribute('data-id'), '105');
            await rows.first().click();
            await key('ArrowDown');
            assert.equal(await currentId(), '100');
            await key('Escape');
            await button('Compare balances').click();
            await page.locator('#as-of').fill('2000-12-31');
            await page.getByText('No dated references at this cutoff.').waitFor();
            await page.locator('#reference-date').selectOption('2001-01-01');
            await page.locator('#reconciliation').getByText('Exact', {exact:true}).first().click();
            await page.locator('#reconciliation .exact details summary').first().click();
            await page.locator('#reconciliation button[data-transaction="104"]').first().click();
            await page.locator('#panel').getByText('Lot #14').waitFor();
            await page.keyboard.press('Escape');
            await button('Close balance comparison').click();
            await page.locator('#inactive').check();
            assert.match(await grand.innerText(), /Incomplete/);
            assert.match(await account(4).innerText(), /Inactive/);
            assert.match(await account(4).innerText(), /—\s+Incomplete · GBP/);
            await account(4).click();
            await page.getByText('No matching transactions').waitFor();
            await page.locator('#all').click();
            await search.fill('Travel');
            await page.getByText('Station ticket').first().waitFor();
            await page.locator('tbody button').first().focus();
            await page.keyboard.press('Enter');
            await page.getByText('Travel › Train', {exact:true}).waitFor();
            await page.keyboard.press('Escape');
            await search.clear();
            await page.locator('tbody button[data-id="101"]').click();
            await button('View transfer').click();
            await page.locator('dialog').getByText('Savings', {exact:true}).first().waitFor();
            assert.equal(await page.locator('tr[aria-current=true]').count(), 0);
            await button('Back').click();
            assert.equal(await currentId(), '101');
            await button('View transfer').waitFor();
            await button('Close').click();
            assert.equal(await rows.count(), 5);
            await page.locator('#closed').check();
            assert.match(await account(2).innerText(), /Closed/);
            assert.doesNotMatch(await account(2).innerText(), /Inactive/);
            if (process.env.Q2_SCREENSHOTS) await page.screenshot({path:process.env.Q2_SCREENSHOTS + '/states.png'});
            assert.equal(await rows.count(), 6);
            await page.locator('#checks').click();
            await page.getByText('Unknown investment action', {exact:true}).click();
            await page.locator('dialog').getByText('Action 999', {exact:true}).first().click();
            await page.getByText('Missing position', {exact:true}).first().waitFor();
            await page.keyboard.press('Escape');
            await page.locator('#panel-title').getByText('Unknown investment action').waitFor();
            await key('Escape');
            await key('Escape');
            await page.locator('tbody button[data-id="104"]').click();
            await page.locator('dialog').getByText('0.12345678', {exact:true}).first().waitFor();
            await button('Lot #14').click();
            await page.getByText('Related transactions').waitFor();
            await page.keyboard.press('Escape');
            assert.equal(await currentId(), '104');
            await key('Escape');
            await page.setViewportSize({width:375, height:760});
            await button('Show accounts').click();
            await page.locator('#all').click();
            assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);
            await page.getByText('Read-only', {exact:true}).waitFor();
            await page.locator('tbody button').first().click();
            assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);
        }
        assert.deepEqual(errors, []);
        assert.equal(requests.filter(x => x.endsWith('/snapshot')).length, ['edits','reviews','statements'].includes(mode) ? 2 : 1);
        assert(requests.every(x => x.startsWith(new URL(url).origin + '/')));
        console.log('Passed', mode);
    } finally {
        if (errors.length) console.error(errors);
        if (process.env.Q2_SCREENSHOTS)
            await page.screenshot({path:process.env.Q2_SCREENSHOTS + '/' + mode + '.png'});
        await page.close();
        child.kill();
    }
}
(async () => {
    const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
    try {
        await testReload(browser);
        for (const mode of ['statements','checks','reviews','v3','running','history','market','cached','edits','same','navigation','keyboard','native','blank','small','empty','large']) await run(browser, mode);
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
