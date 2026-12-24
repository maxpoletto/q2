# Dated reconciliation

`q2.reconcile.as_of(snapshot, "YYYY-MM-DD")` reads inclusive end-of-day
balances from the same histories the browser receives. The default cutoff
is the latest entered date. All accounts participate, including closed and
inactive accounts. Amounts are decimal strings in the account currency.

`cash_history` sums signed register amounts once per account. Entries,
downloads, target amounts and non-register templates have no additional
cash effect. A missing amount makes the running balance unknown from that
date. An undated movement prevents a reliable cutoff for that account.
Before its first movement an account has no recorded balance. An explicit
zero balance is distinct. Posting gaps count movements whose entered and
posted dates straddle the cutoff or whose posted date is absent. These
are diagnostic and do not change the register date.

The replay also records the cash immediately after each transaction and
any change to its position in memory. Within each entered date, Quicken
order comes first (missing orders sort first), then numeric transaction
ID. Flag rows whose relative order depends on a missing or tied order.
These intermediate states feed [register balances](market.md#register-balances).
Lot boundary checks and dated statement comparisons apply at day end.

## Holdings

Each lot history follows transaction date and parent order. The engine
checks before/after continuity, dated opening and closing records, and
the position totals after each transaction. Missing history stays unknown.
A conflicting order, orphaned change or discontinuity marks the linked
position as uncertain. Unknown units trigger a missing-history review.
Only known quantities participate in numeric discrepancy checks.
Use the dated state for historical units and remaining recorded basis.
The current lot snapshot is only a check on its own effective date.

A separate calculation replays signed register units and explicit split
ratios. The [split calendar](market.md) matches security-level split records
to register splits without changing units a second time. An unmatched
security split on a nonzero position prompts review.
The first divergent transaction is flagged once per period
of disagreement. Unknown actions and placeholder adjustments remain visible.
These checks test consistency inside the source. They don't reconstruct
tax basis independently.

## Dated evidence

**Compare balances** is the browser view of the dated comparisons made by
`q2 reconcile`. It checks the reconstruction of the imported ledger. It
does not clear transactions or mark a statement reconciled.

The backup adapter extracts dated institution ledger balances, closing
balances, available cash and position units, excluding deleted statements.
Positions require a unique security identifier within an account. Unmapped
rows remain visible. Available cash and closing balances provide context.
A possible default zero or a ledger posting gap prevents an exact match.
A reader SQLite export lacks this evidence.

The optional normalized report columns are `date,account_id,position_id,measure,currency,value,places`.
Mappings use IDs in the input file. Keep currency empty for units and
position ID empty for account cash. Dates are inclusive ISO calendar days.
A supplied decimal precision uses round-half-even. Differences are calculated
minus reference. A different day, incompatible currency, missing history or
uncertain calculation cannot produce a verified match. Conflicting references
are retained. Two references conflict only when their possible values
have no overlap at the declared precision. Under half-even rounding,
a half-step boundary belongs to the even result. Institution data and
report evidence remain distinct.

The date selector and CLI identify dates with differences and conflicting
references across the entire history. The comparisons themselves stay
at the selected cutoff. The browser links each comparison to register
movements since the previous comparable observation, or the full history
through that day when there is no previous comparison.

If a reference differs at the close of its effective day but matches the
prior day's recorded balance exactly, Q2 points out the possible cutoff
issue. The signed difference and the selected date stay unchanged.
