# Native Q2 file

A standalone SQLite database has application ID `Q2DB`, user version 1 through 4 and a
single immutable metadata row. The UUID scopes native integer keys. Opening
checks the schema, SQLite integrity and foreign keys before exposing data.
SQLite 3.46.1 can skip CHECK constraint violations on read-only files.
Q2 runs the integrity check on a temporary in-memory copy, which adds
roughly the database size to memory use during validation.
Unknown versions are never upgraded implicitly. Creation uses a private
temporary file in the destination directory, one transaction and an exclusive
hard link after closing and rechecking the file. This requires a filesystem
with hard links. An existing destination is never replaced.

Money and units have separate, fixed per-file scales of 8–18 digits. All
coefficients are signed 64-bit integers. The shortest round-trip decimal
form of a Quicken REAL is parsed at the reader boundary. Precision or range
failures stop publication. Q2 never rounds a value to make it fit. Display
and JSON use decimal strings. Financial totals are computed outside SQLite
to avoid SQL integer overflow and floating-point promotion.

Each imported entity gets a native ID, with its original row key, GUID
and Quicken ID (where available) in `source_records`. The import batch
records the input fingerprint. Transfers are pairs of distinct entries.
Unpaired references are preserved separately. Matching an institution
download to multiple transactions remains possible. External IDs are
indexed and need not be unique. Unrecognized transaction entities remain
outside the account register. Categories are checked for cycles.

Investment events remain attached to the parent transaction by ID. Events
retain placeholders and explicit ratios even when the original transaction
has an unrecognized type. Both lot state and dated changes
survive import. Prices, alternate quote sources, volume, FX rates, split
ratios and evidence use local coefficient and scale pairs. For instance
a stored close of 12345 with close_scale 4 represents 1.2345.

Observation mappings follow the new account and position keys. The original
identifiers remain available in the observations table. Import findings
use source keys so they can be traced to the reader. Reconciliation is
recomputed from ledger rows when the file opens.

Import checks the source row counts against the mappings, transfer pairs,
references, statement matches, tags, investment events and observations.
Opening verifies mapped target keys, rejects cycles and ensures each
entry participates in at most one transfer or reference.

`q2/register_views.sql` constructs connection-local views in memory over
the read-only database. These views rejoin investment events, rebuild
category paths and both transfer directions, and format integer coefficients
as exact decimal strings. The same snapshot and reconciliation queries
then run against all three file types. The views leave the file unchanged.

## Backup and restore

Both commands copy a validated standalone file with SQLite's online
backup API. A pending journal, WAL or shared memory sidecar prevents use.
After closing the destination, Q2 reopens the temporary copy read-only,
validates it and compares every logical row with its source in rowid
order or composite primary key order for tables without rowids. This includes metadata, import history, all prices, evidence and
findings. Comparison streams the two results together. It permits SQLite
header changes and requires identical table contents. Only a verified file
is linked into place. Restore preserves the original UUID and all IDs.

## Version 2

`edits.sql` extends the original schema with a revision counter, account
groups and overrides, manual transfer pairs and dated ECB rates. The
imported ledger and evidence tables retain their definitions. The upgrade
command works on an independent copy and compares every original table
before publishing. Native readers and backups use SQLite read transactions
and file locking so they see a consistent revision.

Edits use a short immediate transaction on an existing file from version 2 onward, with
schema, file UUID and revision checks under lock. Each successful edit
increments the revision. Display overrides reference account IDs.
Manual links pair two existing unpaired entries from distinct accounts
with opposing signs. Same-currency entries must cancel exactly. Imported
references remain intact and only manual links may be undone. The
`settings` section of the native snapshot carries the overrides separately
from the imported rows so they can be reset without reconstructing history.
Validation checks manual pairs on open using the same account, sign,
currency and register membership rules as an edit.

## Version 3

`history.sql` adds series metadata and integer-day observations keyed by
series and proleptic Gregorian ordinal in a `WITHOUT ROWID` table. Each
positive coefficient has a scale of 0–18. Update and delete triggers retain
the previous value, source series and replacement time. Manual overrides
are date specific. Prices from the import remain intact. Additional watch
symbols receive security IDs without any source record, position or cash
movement. The market service rechecks the file identity, schema and UUID
in a fresh SQLite transaction for each request.

Versions 3 and 4 support [statement imports](statements.md) using the
existing batch, download and transaction tables. The same revision
guards settings changes and statement confirmations. A confirmation
also rebuilds the register before committing.

## Version 4

`reviews.sql` adds `reviewed_transfers`, keyed by the imported
`transfer_references.entry_id`. Each row records a decision that the
reference needs no link. Reopening removes that decision. Both actions
use the settings revision and a single entry ID. The original reference,
transaction, amounts and other legs of a split stay intact.

The reader and editor exclude explicitly labeled opening balances from
new reviews and transfer links regardless of amount. A saved review on
an opening balance remains valid and stays out of the pending list.
Validation rejects a review on a manually linked entry.
Both sides of a proposed manual link must be free of reviews. The settings
snapshot carries reviewed IDs separately from the original migration
findings. The upgrade command adds the table to a verified copy, leaving
existing settings, links, prices and rates intact.
