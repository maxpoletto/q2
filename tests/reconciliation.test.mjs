import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import test from 'node:test';
import { datedView } from '../q2/web/reconciliation.mjs';

test('browser selects the same amounts, findings and evidence as Python', () => {
    const [data, dates] = JSON.parse(execFileSync('python3', ['-c', `
import json
from test_reconcile import HISTORY, read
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
