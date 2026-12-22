import { test } from 'node:test';
import assert from 'node:assert/strict';
import { compileQuery } from '../q2/web/search.mjs';
import { matches } from '../q2/web/model.mjs';

const row = {
    payee:'Café Central', account:{name:'Daily card'}, account_id:'1',
    entries:[{category:'Travel:Train'}, {category:'Dining:Café'}],
    amount:'-1999.99999999999999999', currency:'EUR', entered_date:'2026-02-01',
    search:'cafe central station ticket daily card travel:train dining:cafe',
};

test('unique field prefixes, phrases, category paths and ordinary search work together', () => {
    for (const query of ['payee:cafe', 'P:"Café Central" Ca:train ac:card', 'station ticket',
        'category:travel:train', 'Travel:Train', 'account:"Daily card" ticket c:dining',
        'p:central cat:train date:2026 am:<2000eur']) {
        assert.equal(compileQuery(query)(row), true, query);
    }
    for (const query of ['payee:train','account:cafe','cat:ticket','p:"station ticket"',
        'ac:card category:other','payee:card','"ticket station"']) {
        assert.equal(compileQuery(query)(row), false, query);
    }
    assert.equal(matches(row, {query:'ac:card', account:'2'}), false);
    assert.equal(matches(row, {query:'ac:card', from:'2026-02-02'}), false);
});

test('cat:split tests the number of entries independently of labels, notes and actions', () => {
    const one = {...row, entries:[{category:'Split'}], search:'stock split'};
    assert.equal(compileQuery('cat:split')(row), true);
    assert.equal(compileQuery('category:SPLIT')(one), false);
    assert.equal(compileQuery('cat:"split"')(one), true);
    assert.equal(compileQuery('cat:split')({...row, entries:[]}), false);
    assert.equal(compileQuery('cat:split cat:train')(row), true);
});

test('entered dates compare full calendar years or individual days', () => {
    for (const query of ['date:2026','d:>2025','dat:<=2026','date:>=2/1/2026','d:=2026-02-01',
        'd:<2027 d:>12/31/2025']) assert.ok(compileQuery(query)(row), query);
    for (const query of ['d:>2026','d:<2026','date:<1/1/2020','d:<2/1/2026','d:>=2027']) {
        assert.equal(compileQuery(query)(row), false, query);
        assert.equal(compileQuery(query)({...row,entered_date:null}), false, query);
    }
    assert.ok(compileQuery('date:<1/1/2020')({...row,entered_date:'2019-12-31'}));
    assert.ok(compileQuery('date:2/29/2024')({...row,entered_date:'2024-02-29'}));
});

test('amounts compare exactly, with optional currency and explicit direction', () => {
    for (const query of ['am:<2000eur','AMOUNT:EUR', 'amount:>=1999.99EUR', 'am:>-2000',
        'am:<+0', 'amo:-1999.99999999999999999']) assert.ok(compileQuery(query)(row), query);
    for (const query of ['am:2000', 'am:>=2000', 'am:<2000usd', 'am:<=-2000', 'am:>+0']) {
        assert.equal(compileQuery(query)(row), false, query);
    }
    const fits = compileQuery('am:<2000eur');
    for (const amount of ['2000', '-2000.0', '-3000', null]) assert.equal(fits({...row, amount}), false);
    for (const amount of ['1999.99', '-1999.99', '0']) assert.ok(fits({...row,amount}));
    assert.ok(compileQuery('am:1.00')({...row, amount:'-1'}));
    assert.ok(compileQuery('am:>9007199254740992')({...row, amount:'9007199254740993'}));
});

test('malformed expressions give feedback instead of matching an unrelated record', () => {
    for (const query of ['a:foo','am:>','am:>1.23.4','am:2eu','am:1e9','date:0000',
        'date:2/29/2025','d:2026-04-31','d:01/02/03','payee:', 'p:"bad']) {
        assert.throws(() => compileQuery(query), SyntaxError, query);
    }
});
