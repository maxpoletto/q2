# Local market data

The local query service holds the register's dated cash and position
projections and a chronological index of imported positive closes. JSON
serialization of the register excludes that index. A security ID identifies
a series, even with a duplicate, missing or unused ticker. Price queries
return one unit, regardless of ownership. FX quotes give target currency
per unit of base, using direct, inverse or single-bridge rates on the same
publication day. Direct pairs win. Equal-priority conflicts block the point.

The CLI and local service share the same inclusive valuation calculation.
It uses signed cash once and lot quantities after all movements through
the cutoff. Price history never moves units. It skips positions with no
activity and confirmed zeros. It requires consistent lot and register
units and flags missing positions, uncertain quantities, incompatible
dated evidence and unsupported multipliers. A close before a subsequent
split cannot price post-split units. Imported closes are assumed to be
per-unit prices in the security currency. Check that assumption against
a statement, especially for foreign or non-equity instruments.

Each contribution and sum travels as two strings, numerator and positive
denominator. Only the descriptive FX rate can be rounded to 18 places.
Missing FX leaves the local amount visible. An incomplete account has
no value. Its holdings field sums only known contributions. After seven
calendar days without a new price or required FX publication the value
is marked stale. This is a review threshold, independent of market calendars.
