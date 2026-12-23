# Local market data

The local query service holds the register's dated cash and position
projections and a chronological index of imported positive closes. JSON
serialization of the register excludes that index. A security ID identifies
a series, even with a duplicate, missing or unused ticker. The browser hides
32-digit hexadecimal Quicken placeholders and matching parenthetical
suffixes. The source records retain their original values. The catalog
includes an imported ISIN when there is one unambiguous value. Price queries
return one unit, regardless of ownership. FX quotes give target currency
per unit of base, using direct, inverse or single-bridge rates on the same
publication day. Direct pairs win. Equal-priority conflicts block the point.
For one-day balances and sidebar totals the ECB lookup includes the
newest common publications and dates with local quotes. This preserves
cross rates where the two legs came from different sources.

The CLI and local service share the same inclusive valuation calculation.
It uses signed cash once and lot quantities after all movements through
the cutoff. Price history never moves units. It skips positions with no
activity and confirmed zeros. It requires consistent lot and register
units and flags missing positions, uncertain quantities, incompatible
dated evidence and unsupported multipliers. Imported closes are assumed to be
per-unit prices in the security currency. Check that assumption against
a statement, especially for foreign or non-equity instruments.

Each contribution and sum travels as two strings, numerator and positive
denominator. Only the descriptive FX rate can be rounded to 18 places.
Missing FX leaves the local amount visible. An incomplete account has
no value. Its holdings field sums only known contributions. After seven
calendar days without a new price or required FX publication the value
is marked stale. This is a review threshold, independent of market calendars.

## Account history

The authenticated `history` action on `/market` accepts an account ID,
optional inclusive start and end dates and an optional target drawn from
the account currencies. The range defaults to the first entered transaction
through today. Each calendar day uses the shared account calculation,
including cash movements, missing position links and dated evidence.
The service folds earlier cash and position changes into the opening day
and advances through the relevant closes and FX publications in date
order. A native query reads one consistent SQLite snapshot.

Convert the exact account total once, after pricing any foreign holdings
in the account currency. Use the last applicable publication through the
day, even if it predates the requested interval. Each point carries the
oldest contributing close and holding FX dates when available, plus the
reporting rate, date and source for conversions. A null value denotes
a gap. The full breakdown remains a separate one-day balance query.

## Register balances

The authenticated `register` action on `/market` returns sidebar balances
at the requested day and a `running` map keyed by transaction ID. Each row
uses its own entered date, irrespective of the sidebar cutoff. One pass
over all accounts advances the same price and FX cursors as History. It
applies each change to a position after its parent transaction and uses
the closing position history on the last row of each account-day. Dated
changes on days without transactions carry forward too.

Each result includes cash, the exact value or a gap, and any issues.
For investments it includes the priced holdings subtotal and the oldest
contributing price and FX dates. A missing position affects later rows
starting at that transaction. An end-of-day reference discrepancy applies
to the closing row. Integer ranks sort the exact values before display
rounding. The comparison uses the number in each account's currency.

## Split calendar

Quicken may change the lot quantities at the close before shares start
trading on the new basis. Match one register split per position to one
security event with the same exact ratio, on the same date, the following
day or the Monday following a Friday. Collapse identical security events
and ignore 1-for-1 markers. Conflicting ratios and multiple candidates
require review. The lot ledger remains the sole source of dated units.

For a matched event, divide a carried pre-split close by the ratio as
soon as the lot quantities change. Show both prices in the breakdown.
For an earlier row on the split date with pre-split quantities, multiply
a new-basis close by the ratio. Once the quantities and price share the
same basis the raw close applies. The independent chart uses security events
through its end date, even when no units are held. It adjusts prices only
for splits and keeps the observation list on the original basis.

## ECB updates

The worker checks enabled series on start and every ten minutes. It uses
16:00 UTC on weekdays as a conservative cutoff after the usual
[ECB publication window](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html).
One daily table covers a single new day. Longer intervals use the public
ZIP with a seven-day overlap, starting at the first ledger date or the
start of the archive, whichever is later. Include the previous publication
for an opening holiday. The earliest missing currency within a publication
is retried on subsequent archive checks. Holidays have no publication.

Each enabled series keeps the checked interval, success time, first gap
and retry state. An expiring lease serializes workers across processes.
The network request runs outside the transaction. Pause cancels the lease.
On failure the prior values survive and retries back off from five minutes
to six hours. The worker merges validated batches independently of the
settings revision. Browsers poll coverage and retrieve the latest common
rate dates for totals. Browsing a chart requests only the selected range.

In a synthetic test with 500 series of 10,000 points each and no ledger,
the version 3 file occupied 92 MiB. Opening and validating it took 1.0 s,
reading a 10,000-point series took 26 ms and a verified backup took 8.3 s.
Peak process memory was 311 MiB on Linux with temporary files in memory.

## Optional security feed

Each EODHD mapping has a symbol, exchange, security ID, currency, divisor
and optional inclusive listing dates. A provider-specific security ID row
holds the expected ISIN. A paused mapping still participates in valuation.
Detaching changes its identifier namespace so both points and revisions
survive but the mapping is inactive.

The worker uses a server-side environment token and refuses HTTP redirects.
Before each range request it verifies the exact exchange and code, asset
type, unit and ISIN against [Search](https://eodhd.com/financial-apis/search-api-for-stocks-etfs-mutual-funds).
The [EOD endpoint](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes)
returns date-ordered rows. Q2 requires positive representable
[raw closes](https://eodhd.com/help/methodology), skips adjusted prices,
and divides GBX by 100 for GBP holdings. Two values for a day in one
response reject the batch. Different prices across sources produce a
conflict unless a manual price resolves it.

Request the overlap of ledger and listing dates, extending up to seven
days before opening holdings for a prior close. Subsequent updates overlap
the last checked interval by seven days and retry from the earliest
suspected gap. Gaps over seven days are a heuristic. There is no exchange
calendar or guarantee of uninterrupted coverage. The worker uses the
previous UTC weekday for all markets. Authentication and quota errors
defer automated requests for a day. Other failures use exponential backoff.
The UI receives update times and status, never raw provider errors or keys.
