# Statement imports

`q2.statements.parse` takes local bytes. Content selects the adapter.
Statements are independent sections, even inside one investment download.
Each section holds its currency, a masked account hint, a digest of its
format, institution and account identifier, date range, rows, available
balances, positions and issues. Each row retains its source location.
Decimal strings carry all financial quantities. The parser limits file size
to 5 MiB, the number of sections to 64 and the total row count to 10,000.
It excludes DTDs and entity declarations.

- CAMT.053 uses the booked entry amount once. The debit/credit indicator
  determines the direction even for reversals. Batch details preserve
  individual references and amounts. The signed opening balance plus booked
  movements must agree with the signed closing balance when both are present.
  Pending and informational entries are counted separately.
- Viseca merchant CSV uses the purchase date, value date and billed currency.
  Positive purchases become debits and negative amounts become credits.
  Original amounts and currencies are retained. A file may include a payment
  without a card ID but cannot combine different identified cards.
- QFX supports OFX 1.x SGML with closed aggregates and XML. Bank and card
  transactions use signed TRNAMT. The investment reader extracts trades,
  distributions, reinvestments, expenses, bank movements and positions.
  Dates retain the calendar day supplied by the institution. Reinvestment
  has zero net cash and retains the gross distribution and units. Investment
  totals are reported figures, subject to review of fees and withholding.
  The parser rejects unfamiliar investment events.

## Review and posting

`q2.statement_import.File` holds the input digest and parsed sections.
A preview suggests a destination from a previous import of that statement
account, a unique leader in same-day overlaps or a matching institution
name. The user can select an account in the statement currency. A saved
statement identity pointing elsewhere blocks posting. Account numbers
are never written into the native account settings.

Match candidates have the same signed amount in the chosen account within
seven calendar days of a statement date, including posted and value dates.
Investment quantities use the same security identifier and signed units.
A previously seen ID can flag a conflict even outside the date window.
Neither IDs nor scores automatically match anything. Repeated IDs and
repeated same-day amounts require review. A ledger row can only be
selected once per section. Investment sections are comparison-only.

An immediate SQLite transaction checks the revision and recomputes a
digest of the preview, including account and candidates. A batch is keyed
by file digest, format and section number. Each approved source row maps
to a download and an existing or newly posted transaction. Only additions
change cash. Each batch payment becomes an entry of one cash transaction.
Skipped rows leave an ordinal and source path in `import_findings`.
Reopening the same bytes after confirmation shows a processed section,
including after backup and restore. A different export triggers a fresh
review. No changes to the native schema are needed.

The register's Import button opens the local file picker before asking
for a destination. The browser uses the existing register model for split
and transfer details. It calculates net additions in integer ticks and
submits only the review key, revision, section, account, session and
decisions. Receipt links reload the register at the affected account
or transaction.

## Balance comparisons

The preview reads cash at the statement closing date. The browser adds
only proposed new movements through that date and compares the result
with the reported balance, retaining full precision. This check is
advisory. A discrepancy within the statement's own balance arithmetic
blocks posting.

The investment comparison uses the latest Q2 units by position through
the end of the statement. It labels a fallback to register quantities
when lot units are missing. It sums positions by security and adds only
unit movements without a candidate. Missing or ambiguous identifiers
leave the comparison unavailable. A matching quantity depends on those
candidate assumptions. It does not establish cash, tax lots or cost basis.
