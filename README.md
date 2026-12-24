# Q2

Browse a native Q2 file, a Quicken for Mac backup or a reader SQLite export
in a local register. Use Python 3.11+ with SQLite 3.37+ and
serialization support, and a modern browser. Q2 has no third-party Python
runtime dependencies. Its browser libraries are bundled locally.
The reader has been tested with Quicken for Mac 9.2.2.

## Open a register

Keep your financial files under the Git-ignored `data/` directory. If it
doesn't exist, create it with `mkdir -m 700 data` on Unix. From this checkout,
with one backup in that directory, run

```sh
python3 -m q2 data/*.quickenbackup
```

To install the `q2` command, run `python3 -m pip install .` from the project
root in a virtual environment. You can always substitute `python3 -m q2`
for `q2` in this checkout. On Windows use `py` in place of `python3`
and give the full file name. Quote paths containing spaces.

```sh
q2 "data/example.quickenbackup"
q2 data/register.sqlite
q2 data/main.q2
q2
```

Each command opens the default browser and keeps a local server running
until you press Ctrl-C. Close the tab to discard the loaded records.
`q2` reopens the path in `~/.config/q2/last-file`. Without a usable path,
it shows opening instructions. Opening a file never upgrades its schema.
Previously enabled market updates can add observations to files using version 3 or later.

Use `q2 --no-browser` to print a private launch link instead. Anyone with
that link and access to your local server can read the register. Avoid
sharing or logging it. Q2 removes the token from the address bar on load.
You can refresh the same tab while Q2 is running. Refreshing reloads the
startup register with changes saved through this server. Restart Q2 to
pick up external file changes.
To open a new tab, or if your browser blocks session storage, use the
original private link or run `q2` again.

## Create a Q2 file

New files use version 4, which saves transfer review decisions. Versions 1
through 3 retain their existing features. To upgrade, choose a new destination
and open the resulting copy.

```sh
q2 upgrade data/main.q2 data/working.q2
q2 data/working.q2
```

This preserves IDs and checks every original table. The old file stays
unchanged. Opening an older file never upgrades it automatically.

Import directly from a backup to retain the available dated institution
balances and holdings. With one backup in `data/`, run

```sh
python3 -m q2 import data/*.quickenbackup data/main.q2
python3 -m q2 data/main.q2
```

The import prints a count of source records and findings to review. It
preserves the recorded history, including discrepancies. Open **Migration
checks** and **Compare balances** before relying on balances. Quicken backups
and reader exports remain read-only.

To start empty, run `q2 create data/blank.q2`. An existing reader export
can also be imported with `q2 import data/register.sqlite data/from-reader.q2`.
That export lacks the institution observations. To include normalized
[report comparisons](#reconcile-at-a-date) during import, supply
`--references data/checks.csv` with the input file's IDs.

**Q2 files contain unencrypted financial data.** Use a private directory.
File creation and import require a filesystem supporting hard links
and refuse to replace an existing path. Native files use fixed-point
integers for money, units, basis, prices and exchange rates. An amount
outside the supported range or precision stops the import. See the
[native file design](docs/native.md) for details.

## Back up and restore

```sh
python3 -m q2 backup data/main.q2 data/snapshot.q2
python3 -m q2 restore data/snapshot.q2 data/restored.q2
python3 -m q2 data/restored.q2
```

You can also open the backup directly with `q2 data/snapshot.q2`. Both
commands verify every table and preserve the file identity, history,
source mappings and comparisons saved at import. Choose a new destination
each time. Keep copies private and store an additional copy separately.
The original Quicken archive can contain attachments and other information
outside Q2's scope, so retain it too.

## Browse and verify

- Choose an account or **All accounts**. Closed accounts and other inactive
  accounts start hidden. Use the two checkboxes to include them. The sidebar
  shows signed cash plus the value of holdings through the current local date.
  Filters leave them unchanged. A dash indicates an unknown balance.
  Click a value or select an account and click
  **Balance** to inspect its cash, units, closes, FX and contributions at
  any cutoff. **Review movements** opens the relevant lot history.
  A price or FX rate over seven days old marks the value **Stale**.
  Incomplete accounts are excluded from totals. Check prices and units
  against a statement before using these estimates.
- In the register, **Balance** shows the value of that row's account just
  after the transaction, in the account currency. Sorting by payee or
  filtering out earlier transactions leaves each balance unchanged.
  Click **Balance** in the table header to sort by numeric value across
  accounts without converting currencies. Q2 uses the entered date, then
  Quicken's same-day order, then the numeric record ID. Open a transaction
  to see when Q2 used a fallback order or why a balance is missing.
- For investments, the running balance includes cash plus holdings after
  that transaction. Q2 estimates their value using the latest daily closes
  and exchange rates through the entered date. Two trades on the same day
  can have different quantities and share a closing price. Open either row
  to see the cash, holdings and oldest price and FX dates. **Stale** means
  a quote was over seven days old at the time. Later price changes can
  move today's sidebar balance even without another transaction.
- Select an account and click **History** beside **Balance** for its
  daily value from the first dated transaction through today. Deposits
  and withdrawals affect this chart. Use **1Y**, **5Y**, **All** or
  enter dates. The chart starts in the account currency. Choose any
  currency used by an account in the file to convert each day's value
  at the latest rate available that day. The tab remembers your choice.
  The chart uses local history. **Carried forward** means a price or
  rate came from an earlier day. **Stale** means over seven days old.
  Missing data leaves gaps. Click a date, including a gap, to inspect
  the balance and its sources. You can also enter a date and click
  **View balance**, or focus the graph and use ←, → and Enter.
  Press Escape to return.
- **Market data** charts a single share or fund unit, including securities
  you no longer own. Check the name and currency for shared tickers.
  Identical labels include the price coverage dates, then the Q2 security
  ID if the dates also match.
  Choose **Exchange rate** to chart a pair or invert it. Dates filter the
  series independently of the register. Expand **observations** to read
  exact closes, displayed exchange rates, dates and sources.
  Price charts adjust older closes for stock splits through the chart's
  end date. Clear **Adjust chart for splits** to see prices as traded.
  The observations list always shows the original price basis.
  **Security coverage** lists the first and last observations and flags
  ambiguous symbols or missing details.
- Click a group heading to fold or expand it. IRA, Roth IRA, 401(k) and
  403(b) accounts start under **Retirement accounts**. Pressing `a`
  reopens the selected account's group. Use Left/Right on a group heading
  to fold or expand it. The tab remembers folds through a refresh.
- Group headings and **All accounts** total the included accounts, even
  when folded. Use the sidebar cog to include all accounts, show totals
  by currency or convert them to any currency used by an account in this
  file, including closed and inactive accounts. The breakdown lists the
  exchange rates and dates. **Incomplete** means balances are missing or
  amounts remain in their original currency because conversion failed.
- In version 3 or later, open **Market data** and choose **Track another security**
  to add a local ticker without creating an account or buying shares.
  **Manual price** saves a positive close in the listing currency for one
  date. The observation list also shows the original price. Choose that
  date and **Remove override** to use the underlying quote again.
- To get new rates, open the sidebar cog and click **Refresh ECB rates**.
  Q2 downloads the complete [ECB reference table](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html).
  The latest publication may predate today. The sidebar gives the oldest
  rate date used. Check individual dates in the breakdown. Files from
  version 2 onward save the rates for offline use and backups.
  Other sources keep them for the current server session.
- For automatic updates in version 3 or later, open **Market data → ECB exchange
  rate history → Enable ECB history**. This downloads public tables,
  keeps observations for currencies in the file, and checks again on
  startup and daily while running. Inspect coverage, **Refresh now** or
  **Pause updates** there. Pausing preserves saved history. Only published
  rates are available. A currency or a date can be missing.
- In Q2 files from version 2 onward, select an account and use the cog beside its
  title. Rename it or choose a different group, including **New group…**.
  Save applies to this file and its future backups. Empty groups disappear
  from the sidebar but remain available in the picker. **Use defaults**
  followed by **Save** restores the original name and group. Group changes
  leave the account type and transaction categories intact.
- Press `/` to search payees, memos, categories, securities or references.
  Date filters include both endpoints and use the entered date. Click
  column headings to sort. Amount sorting compares the displayed currencies'
  nominal amounts without conversion.
- Open a row by clicking it or pressing Enter on the payee or action.
  Inspect the posted date, splits, transfers and any lot changes. Splits
  appear alphabetically by category path or transfer account name.
  **View transfer** opens the other side even in a hidden account. **Back**
  returns within the detail panel. Escape goes back one level.
- **Go to transfer** selects the other account and focuses its transaction.
  Q2 reveals hidden accounts and clears conflicting filters as needed.
  **Back to source** restores the original view. An account name or a
  Transfer category alone does not identify the other transaction.
- Open **Migration checks → Transfer references** to inspect unlinked entries.
  **Account named, no linked transaction** means Quicken recorded a name
  matching one account, sometimes the source account itself. **Unrecognized
  transfer references** means the reference identified neither an account
  nor a corresponding transaction. Both are clues. Only link entries when
  you recognize both sides of the same movement.
- Use **Find transfer** from either list or from an entry with a transfer
  reference or Transfer category. Ordinary expenses can still appear as
  candidates when you start a search from the other side.
  For a split, the finder uses the amount of the selected entry.
  If Quicken names the source account, choose a different account to search.
  Closed accounts are available. Start within seven days, widen to 30 days or
  choose all dates. Q2 looks for the exact opposite amount in the same
  currency. For a different currency, Q2 converts the selected entry to
  the destination account's currency using the source transaction's
  entered date. Widen the 5% tolerance or show all opposing amounts.
  If that day's rate is missing, **Look up ECB rate** checks the public
  history. Files from version 2 onward save the day's rates for reuse. Without an
  exact-date quote, including on weekends and holidays, Q2 shows all
  opposing amounts in the date range and disables the FX tolerance.
  In version 2 or later, select the matching entry and confirm **Link transfer**.
  **Unlink transfer** reverses a manual link. Both actions preserve the
  original amounts, splits and Quicken references.
- If a reference is fine as it stands, click **Mark reviewed** in either
  transfer list under **Migration checks** or beside the entry in transaction
  details. The finder also offers this action when it finds no candidates.
  It clears just that entry from pending checks, including a single leg of a
  split. Amounts, references, balances and the other entries stay unchanged.
  To undo it or look for a match later, click **Reopen** in **Migration
  checks → Reviewed transfers** or in transaction details. Reviews are
  saved in version 4 files and their backups. For an older Q2 file, first
  [upgrade a copy](#create-a-q2-file).
- Scroll through all matching transactions with the wheel, trackpad or
  scrollbar. The column headings stay visible. Use ↑ / ↓ or `i` / `k` to
  move one row at a time. The row stays highlighted while you inspect it.
  Moving in the detail panel replaces the current transaction. Closing the
  panel returns focus to the row you reached.
- **Migration checks** includes hidden accounts. Select a check to see its
  affected records. The badge counts findings, so one record can contribute
  to several checks. Review items highlight ambiguous source data.
  Consistency checks compare records inside the source.
  When you open a transaction from a check, ↑ / ↓ and `i` / `k` move
  within that check, regardless of register filters. Esc returns to the list.
  Q2 treats **Opening Balance** and **Opening Cash Balance** as starting
  amounts, including nonzero balances such as mortgage principal. These
  entries stay in the register and skip transfer review. Search for
  `cat:opening` to find them. Existing links and the original Quicken
  references are preserved.
- **Compare balances** checks Q2's cash, units and cost basis against dated
  records from Quicken or a [report you supply](#reconcile-at-a-date).
  Pick a **Reference date** to see what agrees or differs on that day.
  Expand a comparison to inspect the movements behind it. This check is
  read-only. It leaves cleared and reconciled statuses unchanged.

The register reloads after a confirmed import. External requests require a manual lookup, a
refresh or enabling market updates. See the [local server
design](docs/launcher.md) and [snapshot format](docs/snapshot.md) for details.

## Import a statement

Open a version 3 or 4 Q2 file with an existing destination account.
Use **Import** above the account list, then choose a local file up to 5 MiB.
Q2 reads CAMT.053 XML, Viseca merchant CSV and bank or card QFX/OFX.
Investment QFX files support preview only. Choose each statement in a
multi-account file separately to inspect events and reported holdings.
Expand **Reported holdings** to see how the quantities would compare if
every event with a candidate were already recorded. **Register only**
means the quantity comes from transactions because lot units are unavailable.
This comparison does not create lots, trades or cash adjustments.

1. Check the **Destination account** after selecting the file. Q2 explains
   its suggestion. Only accounts in the statement currency are listed.
   A previous confirmed import can identify the account on later exports.
2. Use **Needs review** to see unresolved rows. Q2 suggests **Add** when
   it sees no duplicate clues. Check the other rows too. Candidate detection
   can miss a payment recorded on a different date or for a different amount.
   Expand source details, categories or splits to compare. **Match** links a
   download without changing the existing transaction. **Skip** leaves the
   row out. Use **Add** for a distinct purchase, even an identical one.
3. Choose **Review changes** and check the totals. When a closing balance is
   available, Q2 compares it with projected cash on that date. Check any
   difference before proceeding. **Confirm import** saves
   that section in one operation. Cancel or press Esc before confirming to
   leave the file unchanged. New cash transactions are uncategorized.
   A CAMT batch appears once, with a split for each itemized payment.
4. Use the receipt to open an affected row or return to the account.
   The exact same file and section cannot be confirmed twice, including
   skipped rows. A different export requires a new review.

The [statement importer](docs/statements.md) checks signed amounts,
statement balances and batch totals. It does not send statements to
external services. General CSV configuration and MT940 are unsupported.

## Optional daily security prices

Imported and manual prices work offline. For automatic prices on files
using version 3 or later, set `Q2_EODHD_TOKEN` in the environment that starts
Q2. Only use the token with files you trust. Enabled listings in a restored file also
resume downloads when the key is present. Check the provider's
[history limits and quotas](https://eodhd.com/help/plans) first.

1. Open **Market data**, select a security and expand **Daily prices
   from EODHD**. Check the share class, listing currency and price unit.
2. Enter the provider symbol with its exchange, such as `GOOG.US`, and
   the security's ISIN. Supply the first and last trading dates if known.
   For a ticker change, use separate listings with disjoint dates.
3. Choose **Enable listing** to send the symbol, exchange and requested
   dates to EODHD. Each update uses a listing search and a daily price
   request. Quantities, accounts and transactions stay local.
4. Review the coverage and latest close. **Pause listing** retains
   downloaded quotes. **Detach listing** after pausing removes them from
   charts and valuations while preserving the source history in the file.
   A disagreement with an imported close needs a dated manual price.

Automatic history starts at the later of the earliest register activity
and the listing date. With neither date available, Q2 requests one year.
The latest requested date is the preceding completed UTC weekday.
Market holidays, suspensions, identifier mismatches and provider limits
can leave gaps. See [market data](docs/market.md) for the checks and limits.

## Search the register

Combine space-separated terms to narrow the results. Quote phrases to
keep them together. Search ignores case and accents. Field names accept
any unambiguous prefix. Use `ac:` for account and `am:` for amount.

| Search | Matches |
| --- | --- |
| `payee:"Cafe Central" ac:daily` | Payee phrase and account name |
| `category:travel:train` | A matching category path in any entry |
| `cat:split` | Transactions with more than one entry |
| `cat:"split"` | The word “split” in a category name |
| `date:2026` or `d:>2025` | In 2026, or from 2026 onward, respectively |
| `date:<1/1/2020` | Before January 1, 2020 |
| `am:<2000eur` | Euro debits and credits smaller than €2,000 in magnitude |
| `amount:<-100USD` | US dollar debits larger than $100 |
| `am:eur cat:split` | Split transactions in euros |

Dates use the entered day. Use `YYYY`, `M/D/YYYY` or `YYYY-MM-DD`.
Dates and amounts accept `=`, `<`, `<=`, `>` and `>=`. An explicit
`+` or `-` compares signed amounts. Without a currency code the same
numeric comparison applies in every currency. Search stays within the
selected account, visibility settings and date range.

## Keyboard shortcuts

Press `?` or click the question mark next to Clear for help and search
examples. The shortcuts work outside text inputs.

| Key | Action |
| --- | --- |
| `a` | Focus the selected account, opening the account list on narrow screens |
| `t` | Return to the transaction list |
| ↑ / ↓ or `i` / `k` | Move up or down through accounts, transactions or open transaction details |
| Page Up / Page Down | Move one screen in the register or transaction details |
| Home / End | Jump to the first or last matching transaction |
| Enter | Select the focused account, open the focused transaction or move from search to its results |
| `/` | Focus search |
| Esc | Go back one level or leave search with the filters applied |
| Backspace | Clear the search and both dates while keeping the selected account |

## Reconcile at a date

```sh
python3 -m q2 reconcile data/main.q2
python3 -m q2 reconcile data/main.q2 --as-of 2025-12-31
python3 -m q2 reconcile data/main.q2 --json
```

The default date is the last entered transaction. The summary shows counts
and flags reference dates worth reviewing. **JSON contains private values
and identifiers.** Use it to identify the accounts and positions for
optional report comparisons. Pass `--references data/checks.csv` to the
register or reconcile command. Q2 expects a normalized CSV like this
synthetic example.

```csv
date,account_id,position_id,measure,currency,value,places
2025-12-31,1,,cash,EUR,-35.25,2
2025-12-31,2,15,units,,12.345,3
2025-12-31,2,15,basis,USD,100.00,2
```

Copy IDs exactly as shown for the opened file, without adding leading
zeros. Q2 assigns new IDs during import and keeps the mapping to the
originals. Leave places blank for exact comparison.
Specify places only for known report rounding (half-even). See
[reconciliation](docs/reconciliation.md) for limits. A comparison applies
only to its effective date. Cash follows entered dates, while posting
gaps can prevent comparison with a bank. Remaining cost basis follows
recorded lot changes. Independent reports can help verify both.

`q2 reconcile FILE --as-of YYYY-MM-DD --json` includes a private
`valuation` breakdown. Account value adds signed cash and holdings at
their last available close through that date. Review incomplete accounts,
quote dates and the [valuation rules](docs/market.md) before relying on totals.

## Quicken command-line reader

To print an aggregate report without opening the browser, run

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

This query shows all source references without a confirmed second entry,
including opening balances omitted from migration checks.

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
  Quicken investment code 7 appears as **Miscellaneous Expense**. Search
  for `"Miscellaneous Expense"` to find these transactions. Their original
  categories, such as **Fees & Charges**, remain searchable with `cat:`.
  `unmatched_lots` lists lots whose initial or latest snapshot lacks a matching
  dated change in units and cost basis. The checks measure internal consistency.
  Compare balances and open lots with Quicken before relying on a migration.
- This targets the observed Mac schema. Encrypted backups, Windows files,
  databases over 512 MiB and snapshots with pending journals are unsupported.
  The projection omits attachments, reports, schedules, app settings and
  online banking configuration. [Statement imports](#import-a-statement)
  run separately from Quicken migration.

## Tests

The Python, JavaScript and browser tests live in `tests/`. From the project
root, run `python3 -m unittest -v` and `node --test tests/*.test.mjs`.
To run a single Python module, use a command such as
`python3 -m unittest -v tests.test_market`.
The HTTP tests need permission to bind a loopback port. Browser tests in
`node tests/browser.cjs` additionally require Playwright for Node and its
Chromium browser. Set `CHROMIUM_PATH` to use a local Chromium executable.
The suites share synthetic data builders in `tests/fixtures.py` and a
sample ledger in `tests/test_backup.sql`. They never use your financial files.
The source archive includes the test suite. The installed wheel omits it.
