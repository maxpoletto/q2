Q2 is a light-weight web-based alternative to Quicken that adds first-class
support for multiple currencies, support for international standard file formats
(ISO 20022, etc.), and AI-enhanced transaction classification and investment
support.

# Core features

- Web app designed to run locally.
  - So "$ q2 <data file>" starts a server on a transient port and opens the
    default browser pointing there.
  - ~/.config/q2 remembers the last data file, so "$ q2" does the right thing.
  - Should be portable across Mac, Linux, Windows.

- Support starting empty or from Quicken backup.

- Support adding/removing accounts. Support all standard account types: normal bank accounts
  (interest-bearing or not), mutual funds, brokerages, retirement accounts, loans, mortgages.

- Modular, pluggable importers (I expect this to be one of the primary Python
  parts):
  - OFX/QFX
  - CAMT053
  - Different CSV formats, TBD.
  - Stretch: support Quicken Webconnect (not sure if possible given proprietary
    nature).
  - Stretch: using Open AI API, support login + screen scraping for legacy sites
    that do not support structured export.

- First-class support multiple currencies (one currency per account). In
  particular:
  - Support/show historical data (tabular and graph) on exchange rates among all
    currencies used across accounts.
  - Unlike in Quicken, link a transfer between two accounts with different
    currencies, fixing the exchange rate at time of transfer. Report market
    exchange rate and actual exchange rate that occurred at transfer, and
    consequently the overhead paid.
  - Show account values over time (per account, or any combination, including
    total net work) in any of the currencies.

- Support historical asset prices (necessary for historical reporting, net
  worth calculations, etc).

- Support Quicken notion of hidden/disabled accounts (e.g., old closed accounts).

- Hierarchical categories. Example: Shopping > Clothing, Shopping > Sports
  Equipment, Donations > Health, etc.

- Backups of all data (including historical data that could be rebuilt from
  external sources) on demand, and ability to quickly bring up an identical
  instance from a backup.

# Future features

- Support using Open AI API to clean up / standardize category labels (and maybe
  to generate regexp-based rules for categorizing new incoming transactions).

- Simulate ETFs. US expats generally cannot use foreign-domiciled ETFs due to
  punitive PFIC tax rules. Idea is to allow the user to specify a position
  breakdown corresponding to an ETF (e.g., for iShares SMI® ETF see
  data/CSSMI_holdings.csv), and then produce an asset file that can be used to
  plan trades in brokerages. Concretely, only support Interactive Brokers for
  now. Maybe use Open AI API to enable flexible parsing of arbitrary CSVs.

# Some design elements

- Python + JS stack with minimal external dependencies.
  - Chart.js for graphs.
  - Consider sortable-table in ~/src/jsutil for sortable tabular display. See
    ~/src/abies for extensions to this implementation.
- Simple, clean, 2D interface.
- Consider one load on startup, then keeping everything in browser, since ~24
  years of history are just ~10 MB compressed. (But I am open to reconsidering
  this.)

# Development

- All user financial data in data/, 0700, gitignored.

- All development driven by adversarial testing. Always start with failing
  tests, strive for full test coverage.

- Smallish, human-understandable commits, with commit messages that have a
  one-line summary, 2-4 lines more detail if necessary, and wrap at 80 chars.

- For any major work item, document written plan and pause for review before
  implementation.

- Documentation (README.md + docs/*.md) is kept in sync with any dev work. Plan
  documentation (docs/plan/\*.md) is gitignored. Committed documentation
  (README.md + docs/\*.md) describes current state, not historical evolution. In
  general, README.md should be sufficient end-user documentation; docs/ contains
  architecture and implementation documentation.
