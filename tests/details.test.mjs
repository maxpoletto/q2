import { test } from 'node:test';
import assert from 'node:assert/strict';
import { splitDetails } from '../q2/web/details.mjs';

test('the same split recipients appear in the same order without changing source entries', () => {
    const accounts = new Map([['4', {name:'Mortgage'}], ['7', {name:'escrow'}]]);
    const entries = [
        {category:'Mortgage interest', amount:'-50'},
        {other_account_id:'4', transfer_ref:'999', transfer_status:'paired', amount:'-100'},
        {other_account_id:'7', transfer_status:'account_only', transfer_ref:'escrow', amount:'-8'},
    ];
    for (const source of [entries, [...entries].reverse()]) {
        const details = splitDetails(Object.freeze(source), accounts);
        assert.deepEqual(details.map(d => d.recipient), ['escrow', 'Mortgage', 'Mortgage interest']);
        assert.deepEqual(details.map(d => d.entry.amount), ['-8', '-100', '-50']);
    }
});

test('equal labels keep their source sequence and unknown transfers keep their reference', () => {
    const entries = [
        {category:'Tax', note:'first'}, {category:'Tax', note:'second'},
        {transfer_ref:'Bank', transfer_status:'unresolved'}, {},
    ];
    const details = splitDetails(entries, new Map());
    assert.deepEqual(details.map(d => d.recipient), ['Bank', 'Tax', 'Tax', 'Uncategorized']);
    assert.deepEqual(details.map(d => d.entry.note), [undefined, 'first', 'second', undefined]);
});
