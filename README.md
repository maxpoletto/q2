# Q2

Run `python3 -m q2 data/*.quickenbackup` or `python3 -m q2 data/register.sqlite`
to open a read-only snapshot in the default browser. See [local launch](docs/launcher.md)
for installation and privacy details.

## Quicken for Mac backup reader

Read the financial records in an unencrypted `.quickenbackup` locally. The
reader has been tested with Quicken for Mac 9.2.2. It uses Python 3.11 or
newer with the standard library's SQLite serialization support.

## Run it

From the project root, keep backups and exports in the Git-ignored `data/`
directory. On Unix, create it with owner-only access using `mkdir -m 700 data`
if it doesn't exist. With one backup there, print an aggregate report with

```sh
python3 quicken.py data/*.quickenbackup
```

The reader opens the ZIP for reading, loads the single `.quicken/data` member
into memory and checks the SQLite database. It builds a separate database in
memory using [quicken.sql](q2/quicken.sql). The default command prints counts
and dates and leaves no financial export on disk.

To keep a standalone SQLite copy for queries or migration, supply a new path.

```sh
python3 quicken.py data/*.quickenbackup --export data/register.sqlite
sqlite3 -readonly data/register.sqlite
```

**The export contains unencrypted financial data.** The reader creates it
with owner-only permissions on Unix and refuses to overwrite existing files.
Payee names, memos, statement identifiers and other sensitive information
are included. Keep it private.

## Query the register

The Python API exposes the same tables and views without a persistent copy.
Use `quicken.migration_checks(db)` for the record IDs behind the summary.
The returned IDs are strings so a browser can preserve large integer keys.

```python
from pathlib import Path
from quicken import open_backup

with open_backup(next(Path("data").glob("*.quickenbackup"))) as db:
    for row in db.execute("""
        SELECT currency, count(*) AS transactions, min(entered_date) AS earliest
        FROM register GROUP BY currency
    """):
        print(dict(row))
```

| Table or view | Use |
| --- | --- |
| `register` | One row per cash flow or investment transaction, with account, currency, payee and security information. |
| `transactions` | Underlying records, including any other transaction entities. The `entity` names come from the backup's Core Data model. |
| `entry_details` | One row per allocation, with category path and transfer links. Join on `transaction_id = register.id`. Use the entry amount for category totals. |
| `accounts`, `payees`, `actions`, `categories`, `tags`, `entry_tags` | Account and classification data. Category names may repeat under different parents. |
| `downloads` | Original statement records, including unmatched downloads. Join through `register.download_id`. A single download can be linked to multiple transactions. |
| `positions`, `securities`, `security_ids` | Links between accounts, securities and their identifiers. A historical position can have zero remaining units. |
| `lots`, `lot_changes`, `lot_assignments` | Acquisition dates, unit counts, cost basis, changes and links to transactions. |
| `prices`, `price_details`, `security_splits`, `exchange_rates` | Quicken's recorded price history, quote sources, split ratios and currency pairs. |

Inspect transfers that lack a confirmed second entry with this query.

```sql
SELECT r.entered_date, r.account, e.amount, r.currency, e.transfer_ref,
       e.transfer_status, a.name AS possible_destination
FROM entry_details e
JOIN register r ON r.id = e.transaction_id
LEFT JOIN accounts a ON a.id = e.other_account_id
WHERE e.transfer_status IN ('account_only', 'unresolved')
ORDER BY r.entered_date, r.id, e.sequence;
```

For investments, check rows with unknown actions or missing position links.

```sql
SELECT id, entered_date, account, type_code, investment_action, ticker,
       units, amount, cost_basis, note
FROM register
WHERE entity = 'InvestmentTransaction'
  AND (investment_action IS NULL OR position_id IS NULL)
ORDER BY entered_date, order_id, id;
```

## Interpretation and limits

- The reader keeps closed accounts and excludes rows marked deleted.
  The integer `id` columns preserve database keys within this snapshot.
  Quicken IDs and GUIDs are separate fields where available.
- Dates use the UTC calendar day relative to the Core Data epoch of
  January 1, 2001. `entered_date` is the register date. The bank's
  `posted_date` may differ or be absent.
- Amounts, quantities and prices retain the source SQLite numeric values.
  The split check sums their decimal representations without rounding to
  cents. Keep currencies separate when totaling amounts.
- A paired transfer requires reciprocal entry Quicken IDs. An exact unique
  account name gives an account-only reference. The reader preserves the
  original reference even when it cannot find a match.
- Investment action labels are inferred from observed type codes, categories
  and unit movements. Unknown actions have a null label and retain their code.
  `unmatched_lots` lists lots whose initial or latest snapshot lacks a matching
  dated change in units and cost basis. The checks measure internal consistency.
  Compare balances and open lots with Quicken before relying on a migration.
- This targets the observed Mac schema. Encrypted backups, Windows files,
  databases over 512 MiB and snapshots with pending journals are unsupported.
  The projection omits attachments, reports, schedules, app settings and
  online banking configuration. It does not import MT940 or CAMT.053 statements.

Run `python3 -m unittest -v` to test with a synthetic backup. The tests do
not access your financial files.
