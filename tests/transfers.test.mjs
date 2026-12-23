import test from 'node:test';
import assert from 'node:assert/strict';
import {candidates} from '../q2/web/transfers.mjs';

const source = {id:'a',transaction_id:'1',amount:'-10'};
const register = new Map();
function row(id,account_id,currency,entered_date,...entries) {
    register.set(id,{id,account_id,currency,entered_date,entries});
}
row('1','A','EUR','2026-02-10',source);
row('2','B','USD','2026-02-11',{id:'b',amount:'11.05'},{id:'c',amount:'12'},{id:'d',amount:'-11'});
row('3','B','USD','2026-02-11',{id:'e',amount:'11.01'},{id:'f',amount:'11',transfer_status:'paired'});
row('4','B','USD','2026-01-01',{id:'g',amount:'11'});
row('5','C','EUR','2026-02-09',{id:'h',amount:'10.000'},{id:'i',amount:'9.99999999'});
const model = {register, accounts:new Map([['B',{currency:'USD'}],['C',{currency:'EUR'}]])};
const quotes = [['2026-02-09','EUR','USD','1.1','Quicken'],['2026-02-12','EUR','USD','2','ECB']];
const ids = result => result.matches.map(m => m.entry.id);

test('rank unpaired split entries by exact opposing amount and dated FX distance', () => {
    assert.deepEqual(ids(candidates(model,source,'C',quotes)),['h']);
    const result = candidates(model,source,'B',quotes);
    assert.deepEqual(ids(result),['e','b']);
    assert.equal(result.rate.day,'2026-02-09');
    assert.deepEqual(ids(candidates(model,source,'B',quotes,Infinity,Infinity)),['e','b','c','g']);
    assert.deepEqual(ids(candidates(model,source,'B',[],7)),['b','c','e']);
    assert.deepEqual(ids(candidates(model,source,'A',quotes)),[]);
});

test('a later rate is marked as an estimate and unknown dates need all dates', () => {
    const result = candidates(model,source,'B',quotes.slice(1),7,Infinity);
    assert.ok(result.later);
    assert.deepEqual(ids(candidates(model,source,'B',[] ,30)),['b','c','e']);
    row('6','C','EUR',null,{id:'j',amount:'10'});
    assert.deepEqual(ids(candidates(model,source,'C',quotes,Infinity)),['h','j']);
});
