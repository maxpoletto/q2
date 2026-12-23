import { test } from 'node:test';
import assert from 'node:assert/strict';
import { amountText, amountRanks, balanceText, buildModel, isVisible, matches } from '../q2/web/model.mjs';
import { securityParts, catalogLabels } from '../q2/web/model.mjs';

test('hide Quicken GUID placeholders and retain distinct listings', () => {
    const guid = 'abcd1234'.repeat(4);
    const fund = {name:'College (Passive) ('+guid+')',ticker:guid,currency:'USD'};
    assert.deepEqual(securityParts(fund),{name:'College (Passive)',ticker:''});
    const stock = {name:'Example',ticker:'ABC',currency:'USD'};
    const labels = catalogLabels({7:fund,8:stock,9:stock,10:{...stock,currency:'CAD'}});
    assert.equal(labels[7],'College (Passive) · USD');
    assert.equal(labels[8],'ABC · Example · USD · #8');
    assert.equal(labels[9],'ABC · Example · USD · #9');
    assert.equal(labels[10],'ABC · Example · CAD');
    assert.equal(securityParts({name:'Other (Class A)',ticker:'DEAD'}).ticker,'DEAD');
    assert.equal(fund.ticker,guid);
});

test('prefer price dates when several local funds share a display name', () => {
    const fund = {name:'Education fund',currency:'USD'};
    const older = {...fund,oldest:'2021-12-10',newest:'2022-03-15'};
    const labels = catalogLabels({1:older,2:{...fund,oldest:'2022-03-15',newest:'2022-05-09'},
        3:{name:'Energy fund',ticker:'Energy fund',currency:'USD'}});
    assert.equal(labels[1],'Education fund · USD · 2021-12-10 – 2022-03-15');
    assert.equal(labels[2],'Education fund · USD · 2022-03-15 – 2022-05-09');
    assert.equal(labels[3],'Energy fund · USD');
});

test('decimal ordering preserves sub-cent values, sign and unsafe integers', () => {
    const amounts = ['0.0012', '-0.0000000000000000005', '9007199254740993',
        '9007199254740992', '-1.050', '0', '0.00120', null];
    const ranks = amountRanks(amounts);
    assert.deepEqual(amounts.map(x => ranks.get(x)), [4, 2, 6, 5, 1, 3, 4, 0]);
    assert.equal(amountText('9007199254740993.0010001'), '9,007,199,254,740,993.0010001');
    assert.equal(amountText('-0.3'), '−0.30');
    assert.equal(amountText('0'), '0.00');
    assert.equal(amountText(null), '—');
});

test('balances round once in account currency and distinguish zero from a gap', () => {
    assert.equal(balanceText(['9007199254740993015','1000'],'EUR'), '9,007,199,254,740,993.02');
    assert.equal(balanceText(['-69','2'],'JPY'), '−34');
    assert.equal(balanceText(['1','3'],'KWD'), '0.333');
    assert.equal(balanceText(['0','1'],'USD'), '0.00');
    assert.equal(balanceText(null,'USD'), '—');
});

test('closed and inactive are independent visibility groups', () => {
    assert.equal(isVisible({closed: 1, active: 0}, {closed: true}), true);
    assert.equal(isVisible({closed: 1, active: 0}, {inactive: true}), false);
    assert.equal(isVisible({closed: 0, active: 0}, {}), false);
    assert.equal(isVisible({closed: 0, active: 0}, {inactive: true}), true);
    assert.equal(isVisible({active: null}, {}), true);
});

test('links use IDs, never payee or account names, and search includes every split', () => {
    const blank = {columns: [], rows: []};
    const data = {
        accounts: {columns: ['id', 'name'], rows: [['1', 'A'], ['2', 'A']]},
        register: {columns: ['id', 'account_id', 'entered_date', 'amount', 'payee', 'security'],
            rows: [['5','1','2010-01-01','0','Café', 'Fund'], ['6','2','2010-01-01','1']]},
        entries: {columns: ['id', 'transaction_id', 'category', 'note', 'other_transaction_id'],
            rows: [['7','5', 'One'], ['8','5', 'Travel:Train','Geneva','6']]},
        changes: blank, lots: blank,
    };
    const model = buildModel(data);
    const row = model.register.get('5');
    assert.equal(row.entries.length, 2);
    assert.equal(model.register.get(row.entries[1].other_transaction_id).account.id, '2');
    for (const query of ['café','CAFE', 'Train', 'Geneva', 'FUND']) {
        assert.ok(matches(row, {query, from: '2010-01-01', to: '2010-01-01'}));
    }
    assert.equal(matches(row, {account: '2'}), false);
    assert.equal(matches(row, {to: '2009-12-31'}), false);
    assert.equal(matches(row, {from: '2010-01-02'}), false);
});
