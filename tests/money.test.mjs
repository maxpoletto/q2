import test from 'node:test';
import assert from 'node:assert/strict';
import {decimal, rounded, ratesAt, totals} from '../q2/web/money.mjs';

const day = '2026-02-14';
const fx = [
    ['2026-02-12', 'EUR', 'USD', '1.10', 'Quicken'],
    ['2026-02-13', 'EUR', 'USD', '1.2', 'Quicken'],
    ['2026-02-13', 'EUR', 'CHF', '0.96', 'Quicken'],
    ['2026-02-15', 'EUR', 'CHF', '5', 'Manual'],
    ['2026-02-14', 'CHF', 'USD', '0', 'Quicken'],
];
const accounts = ['EUR','EUR','CHF','JPY','USD'].map((currency,id) => ({id,currency}));
const cash = new Map(['0.005','0.005','-0.96','200',null].map((amount,i) => [i,{amount}]));

test('account values retain fractional contributions through grouping', () => {
    const values = new Map([[0,{value:['1','3'],stale:true}],[1,{value:['1','3']}]]);
    const result = totals(accounts.slice(0,2),values,'',null);
    assert.deepEqual(result.lines,[['EUR','0.67']]);
    assert.ok(result.stale);
});

test('dated quotes, inverse, cross, manual priority, conflicts and missing paths', () => {
    const rate = ratesAt(fx, day);
    assert.equal(rounded(rate('CHF','USD').value, 4), '1.2500');
    assert.equal(rounded(rate('USD','EUR').value, 4), '0.8333');
    assert.equal(rate('USD','JPY'), null);
    assert.equal(rate('CHF','USD').day, '2026-02-13');
    const manual = ['2026-02-13','EUR','USD','1.3','Manual'];
    assert.equal(ratesAt([...fx,manual],day)('USD','EUR').source, 'Manual');
    assert.equal(ratesAt([...fx,[...manual.slice(0,3),'1.4','Quicken']],day)('EUR','USD').conflict,true);
    assert.equal(ratesAt(fx,'2026-02-12')('USD','CHF'),null);
    assert.equal(ratesAt([...fx,['2026-02-14','USD','CHF','0.9','ECB']],day)('CHF','USD').source,'ECB');
});

test('signed cash, incomplete amounts and unconverted currency stay distinct', () => {
    const rate = ratesAt(fx,day);
    const all = totals(accounts,cash,'USD',rate);
    assert.deepEqual(all.lines,[['USD','-1.19'],['JPY','200']]);
    assert.equal(all.missing[0].currency,'USD');
    assert.equal(all.details.find(d => d.currency==='JPY').rate,null);
    assert.deepEqual(totals(accounts,cash,'',rate).lines,
        [['CHF','-0.96'],['EUR','0.01'],['JPY','200'],['USD',null]]);
    assert.deepEqual(totals(accounts.slice(-1), cash, 'EUR',rate).lines,[['EUR',null]]);
    cash.set(4,{amount:'0'});
    assert.deepEqual(totals(accounts.slice(-1), cash, 'EUR',rate).lines,[['EUR','0.00']]);
});

test('round to even once, including three-place and zero-place currencies', () => {
    assert.equal(rounded(decimal('-0.005'),2),'0.00');
    assert.equal(rounded(decimal('-0.015'),2),'-0.02');
    const list = ['KWD','JPY','JPY'].map((currency,id)=>({currency,id}));
    const values = new Map(['1.0025','9223372036854775807','1'].map((amount,i)=>[i,{amount}]));
    assert.deepEqual(totals(list,values,'',null).lines,[['JPY','9223372036854775808'],['KWD','1.002']]);
});
