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
