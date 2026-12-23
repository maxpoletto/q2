import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import test from 'node:test';
import { cashAt, datedView } from '../q2/web/reconciliation.mjs';

test('sidebar cash is exact, excludes future activity and preserves zero and unknown', () => {
    const data = { cash_history: { columns:['account_id', 'date', 'amount'], rows:[
        ['1', '2024-01-01', '1'], ['1', '2024-02-01', '-9007199254740993.012345'],
        ['1', '2024-02-02', '9'], ['2', '2024-01-01', '0'], ['3', '2023-12-31', null],
    ]}};
    const cash = cashAt(data, '2024-02-01');
    assert.equal(cash.get('1').amount, '-9007199254740993.012345');
    assert.equal(cash.get('2').amount, '0');
    assert.equal(cash.get('3').amount, null);
    assert.equal(cashAt(data, '2022-05-01').size, 0);
});

test('browser selects the same amounts, findings and evidence as Python', () => {
    const [data, dates] = JSON.parse(execFileSync('python3', ['-c', `
import json
from tests.test_reconcile import HISTORY, read
from q2.reconcile import as_of
from q2.evidence import compare
data = read(HISTORY)
compare(data,[dict(date="2001-01-02", account_id="3", position_id="12", measure="units",
    currency=None, places=None, value="0.11", source="report", source_key="row:1")])
print(json.dumps([data, [as_of(data,d) for d in
    ("2000-12-30","2000-12-31","2001-01-01","2001-01-02","2001-01-03","2001-01-04")]]))
`]));
    for (const result of dates) assert.deepEqual(datedView(data,result.date),result);
});
