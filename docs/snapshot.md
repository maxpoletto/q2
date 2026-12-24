# Browser snapshot

`q2.snapshot.load(path)` reads a Quicken backup in memory or opens a standalone
reader export or [native file](native.md) in read-only mode.
For exports the table and view definitions must match the bundled SQL.
The reader also accepts the exact register view that lacks the code 7
label and shadows it with the current bundled view in memory. A journal
or an incompatible schema causes an error. The reader checks SQLite
integrity, calendar dates and
financial values before sending data. The browser receives a complete
snapshot and never opens SQLite. The snapshot includes positions, split
events, [dated histories, observations and findings](reconciliation.md).

Confirmed statement imports rebuild the same views inside the write
transaction. The server keeps external comparison observations from
`--references` in memory and includes them in each rebuilt snapshot.

Each of `accounts`, `register`, `entries`, `lots` and `changes` contains a
`columns` array and a `rows` array. The first field is the opened file's ID, unique
within its table. All IDs are strings. Register rows arrive in descending
entered date, source order and ID. Entries arrive in source split order.
The detail panel sorts a copy by transfer account name or category path,
using the original order for ties. Unresolved references without a category
use their reference text.
`transaction_id` links entries and lot changes to the register.
`lot_id` links each change to a lot. Transfers only expose another transaction
when both entries reference one another. Download rows never enter the
register independently.
The `transfer_category` flag follows the imported internal Transfer category
and its descendants regardless of display name. It does not imply a pair.

`opening_balances` lists entries whose full payee matches “Opening Balance”
or “Opening Cash Balance” after trimming and case folding. For cash flows
without a payee the same test applies to the action or, if absent, the memo
used as the register title. This includes nonzero balances and splits.
Reciprocal transfer links take precedence. The original reference, status
and account ID stay in `entries`. The signed transaction amount still
contributes once to the register. Entry total checks run independently.

Investment type 7 maps to **Miscellaneous Expense**. The native register
view supplies this label when an older import stored a null action.
The transaction retains code 7 and the entry retains its source category.
With zero units the expense changes cash once and leaves holdings unchanged.

Financial values use plain decimal strings or null. Integer inputs are exact.
For a Quicken SQLite REAL we parse the shortest round-trip spelling as a
Python Decimal once at the boundary. This preserves the information available
in the file. It cannot recover precision the source already lost. Split
validation sums decimals without rounding to currency display precision.
Dates are ISO calendar days.

`checks` contains counts (`paired`, `splits`) plus these arrays.

| Field | Each result |
| --- | --- |
| `entries`, `unknown`, `no_position` | Register ID for a split mismatch, unknown action or missing position |
| `unresolved`, `account_only` | Entry ID and transaction ID |
| `unequal` | Two transaction IDs for a same-currency transfer mismatch |
| `same_account` | Two transaction IDs for a reciprocal pair within one account |
| `unmatched_lots` | Lot ID needing review |
| `broken` | Source table, row key and referenced table |
| `other` | Transaction ID outside the register |

The Python CLI summarizes these same checks. Hidden accounts remain included.

## Rendering and navigation

The browser reconstructs per-table maps keyed by ID. It attaches entries and
lot changes to their parent transactions and indexes searchable text once.
For amount sorting, Q2 pads the decimal strings to a shared scale, compares
the resulting BigInt values and supplies a small integer rank to SortableTable.
No monetary amount is parsed as a JavaScript Number. Sorting ranks never
convert currencies.

The sidebar's `register` query also returns [running balances](market.md#register-balances)
for all transaction IDs. The browser attaches them before filtering and
uses the server's numeric ranks for sorting. Exact ratios are rounded half
to even at the account currency's display scale. A price or rate refresh
updates the visible cells and any open transaction detail. When sorted by
balance, the table reapplies its filter and order and restores the selected
transaction by ID. With limited space, the account name moves under the
payee in **All accounts**.

`RegisterTable` uses SortableTable's headers, ordering and filtering with
pagination disabled. One scrollbar spans the complete result set. The
table keeps visible rows plus a small buffer in the DOM, with spacer
heights derived from the shared CSS row height. Rows in overlapping
windows stay mounted to preserve keyboard focus. A resize observer
keeps the selected transaction visible as the window changes size.

The sidebar and reconciliation use the same dated cash history. The sidebar
checks the local calendar day on load, when tab visibility changes and
once a minute. It displays each balance in its
account currency. Closed takes precedence when both status flags apply.
Group and overall totals sum signed amounts by currency. The `quotes`
rows give date, base, counter currency, rate and source. A positive manual
rate takes precedence over a Quicken rate for its date. A zero manual
field is unused. A unit of the base buys the quoted amount of the counter
currency. The browser uses the latest applicable date through today and
supports inverse and same-day cross rates. Conflicting quotes at equal
priority block conversion. Integer ratios stay exact through summation
and conversion. Round half to even once at the currency's display scale.
The currency and folded groups use tab storage when available.
The sidebar requests [exact account values](market.md) from the local
server. An incomplete account has no amount to include in the subtotal.
The totals picker uses account currencies across the file. Other currencies
in the quote history remain available as intermediates for cross rates.
An unavailable saved currency defaults to **By currency**.

The **History** dialog requests a [daily series](market.md#account-history)
for the selected account independently of register filters. Its reporting
currency uses a separate tab preference. A range or currency change
aborts the previous request. The browser rounds exact ratios for the
readout and uses floating point only for chart coordinates. The shared
Chart.js axis uses UTC calendar dates. Selecting a day by its horizontal
position also works inside a gap. The balance dialog looks up native
contributions for that date and shows the chart conversion when available.

The account settings dialog updates display names and groups by stable ID.
The browser refreshes the search index and register sort keys after Save
without refetching the ledger. Restoring defaults removes the overrides.

`search.mjs` compiles field prefixes, quoted phrases and comparisons
once per query. The account and date range filters also apply. Category
search uses the full entry paths. The reserved `cat:split` test checks
entry count. Date comparisons use ISO days or their four-digit year.
Amount predicates compare integer coefficients after aligning the
scales with BigInt. A malformed predicate reports an inline error.

Related records and migration checks use a stack within the detail dialog.
Each check records the distinct transaction IDs in its own display order.
When inspecting one of those transactions, keyboard navigation follows
that list, including hidden accounts and rows outside the register filter.
After a review or link, it skips other entries removed from that list.
The register highlights the transaction by ID within the filtered sort
order. Adjacent navigation reveals the destination row and replaces the
current detail view in the stack.
Following a transfer or lot link pushes a view. A hidden transaction can
be inspected without changing the filters. Closing migration checks
restores the scroll position even when a finding led to a distant row.
Imported labels and notes are rendered as text.

Keyboard navigation uses focus on ordinary account and transaction buttons.
The register highlights the whole focused row. The account list keeps a
separate focus outline so you can distinguish focus from selection.
Moving through accounts leaves the current selection in place until Enter.
Account traversal skips folded groups. A transfer jump saves the register
filters, scroll, sort, sidebar state and any open review. It reveals the
other transaction by ID and provides a return action.

The browser offers the finder on unlinked transfer references and entries
in the Transfer category tree. Opening balances are excluded as both
sources and candidates. The browser overlays saved manual pairs on the
original entries in both directions. Migration checks count the effective pairs and omit resolved
references. The browser uses the entry IDs in `settings.reviewed` to
separate pending checks from **Reviewed transfers**. Only pending findings
contribute to the badge. After a link, unlink, review or reopen, the lists
are rebuilt from the original findings and the new settings revision.
Reopening preserves the imported distinction between an unrecognized
reference and a named account without a linked transaction.

Each pending reference shows its entry amount alongside a
link to the parent transaction. The checks list and transaction details
open the same finder for the selected entry. Only a different account can
be the destination. The finder compares individual entries, excluding previously
paired and reviewed legs. It ranks by calendar-day distance then by the exact amount
gap. The finder requires the exact entered date of the source transaction
for FX filtering. It converts the selected entry into the chosen account's
currency. Neither the partner's date nor a rate from another day can
exclude candidates. Missing or conflicting quotes disable the FX tolerance.
An estimate never changes either entry. Only a selected pair can be saved.

The last focused transaction is reused only while its button remains in
the rendered rows. Search, the help dialog and reconciliation have separate
focus handling. The register ignores modified shortcuts and text composition.
