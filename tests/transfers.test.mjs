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
const quotes = [['2026-02-10','EUR','USD','1.1','Quicken'],['2026-02-12','EUR','USD','2','ECB']];
const ids = result => result.matches.map(m => m.entry.id);

test('opening amounts cannot be mistaken for the other side of a transfer', () => {
    const account = {id:'6',account_id:'C',entered_date:'2026-02-10',currency:'EUR',
        entries:[{id:'start',amount:'10',opening_balance:true}]};
    const book = {...model,register:new Map([...register,['6',account]])};
    assert.deepEqual(ids(candidates(book,source,'C',quotes)),['h']);
    assert.deepEqual(ids(candidates(book,{...source,opening_balance:true},'C',quotes)),[]);
});

test('a reviewed leg is unavailable on both sides until reopened', () => {
    const reviewed = new Set(['b']);
    const find = () => ids(candidates({...model,reviewed},source,'B',quotes));
    assert.deepEqual(find(),['e']);
    reviewed.add('a');
    assert.deepEqual(find(),[]);
    reviewed.clear();
    assert.deepEqual(find(),['e','b']);
});

test('rank unpaired split entries by exact opposing amount and dated FX distance', () => {
    assert.deepEqual(ids(candidates(model,source,'C',quotes)),['h']);
    const result = candidates(model,source,'B',quotes);
    assert.deepEqual(ids(result),['e','b']);
    assert.equal(result.rate.day,'2026-02-10');
    assert.deepEqual(ids(candidates(model,source,'B',quotes,Infinity,Infinity)),['e','b','c','g']);
    assert.deepEqual(ids(candidates(model,source,'B',[],7)),['b','c','e']);
    assert.deepEqual(ids(candidates(model,source,'A',quotes)),[]);
});

test('no other date can eliminate a candidate, even a partner posting date', () => {
    const stale = ['2026-02-09','EUR','USD','3','Quicken'];
    const later = ['2026-02-11','EUR','USD','2','ECB'];
    for (const rows of [[later], [stale], [later,stale]]) {
        const result = candidates(model,source,'B',rows);
        assert.equal(result.expected,null);
        assert.deepEqual(ids(result),['b','c','e']);
    }
    const cross = [['2026-02-10','CHF','EUR','2','ECB'],['2026-02-10','CHF','USD','2.2','ECB']];
    assert.deepEqual(ids(candidates(model,source,'B',[stale,...cross,later])),['e','b']);
    assert.equal(candidates(model,source,'B',[cross[0],later]).expected,null);
});

test('a missing source day never picks a market rate, including for all dates', () => {
    const undated = {...source,transaction_id:'7'};
    row('7','A','EUR',null,undated);
    assert.equal(candidates(model,undated,'B',quotes,Infinity).expected,null);
    assert.deepEqual(ids(candidates(model,undated,'C',[],Infinity)),['h']);
    assert.deepEqual(ids(candidates(model,source,'B',[] ,30)),['b','c','e']);
    row('6','C','EUR',null,{id:'j',amount:'10'});
    assert.deepEqual(ids(candidates(model,source,'C',quotes,Infinity)),['h','j']);
});
