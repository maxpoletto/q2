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

## Holdings

Each lot history follows transaction date and parent order. The engine
checks before/after continuity, dated opening and closing records, and
the position totals after each transaction. Missing history stays unknown.
A conflicting order or discontinuity marks the position as uncertain.
Use the dated state for historical units and remaining recorded basis.
The current lot snapshot is only a check on its own effective date.

A separate calculation replays signed register units and explicit split
ratios. Security-level split records prompt review and never multiply units
a second time. The first divergent transaction is flagged once per period
of disagreement. Unknown actions and placeholder adjustments remain visible.
These checks test consistency inside the source. They don't reconstruct
tax basis independently.
