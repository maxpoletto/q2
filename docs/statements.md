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
