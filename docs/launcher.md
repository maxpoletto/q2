# Local launch

Run `python3 -m q2 [file]` from the checkout or install the console command
with `python3 -m pip install .`. Q2 reads the file before accepting requests.
The launcher remembers the resolved path of a successfully opened file in
`~/.config/q2/last-file`. This is a local, single-user application.

The server binds an OS-selected loopback port. The snapshot route serves a
precompressed [snapshot](snapshot.md) with a random bearer token generated
at startup. Requests must use the correct host and port, with the same
origin if specified. All assets are local and responses disallow caching.
The server does not log requests. Keep the private link printed with
`--no-browser` or on browser launch failure out of shared logs.

The browser removes the launch link's URL fragment with `replaceState` and
sends the token in the `Authorization` header. After a successful request,
Q2 saves the token in `sessionStorage` for that tab and origin, alongside
the optional display preferences. Reloads reuse it to fetch the current
snapshot. A 403 clears a rejected stored
token. The private link still works when storage is blocked. A duplicated
or restored tab may inherit the token. Ctrl-C stops the server and invalidates
the token. Close the tab to discard the loaded data.

POST `/settings` requires a single matching Host, Origin and bearer token.
Accept JSON only, with a bounded request length. The server selects the
opened file and checks its filesystem identity. A lock serializes changes
and publication of the revised snapshot. On revision conflicts the server
refreshes the saved settings and returns 409. The tab can then reload.

POST `/statement` requires the same authentication and accepts up to 7 MiB
of JSON including the base64 file. The [statement importer](statements.md)
accepts up to 5 MiB of decoded data. Up to four parsed files are kept in
memory under random session keys. Canceling, confirming or closing the
server discards a preview. Only confirmed imports write to a native file
(version 3 or later). The server rebuilds the snapshot and valuations
inside the SQLite transaction and publishes them after commit.

POST `/market` requires the same headers and request limits. It serves
the local [catalog, date ranges and valuations](market.md). The browser
loads Chart.js 4.6.2 locally on demand. The vendored UMD bundle omits its
source map link. See `q2/web/chart.LICENSE`.

An explicit rate refresh requests the public ECB daily XML table from
Python with a fixed URL, an eight-second timeout and a 64 KiB response
limit. No user-supplied destination, currency list or file data enters
the request. Validate the whole table before saving exact coefficients
by date and currency. For read-only sources the server updates only the
in-memory snapshot.

The transfer finder can request one date via the same authenticated rate
operation. Q2 downloads the fixed [ECB historical CSV archive](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html)
and caches it in memory for the current day. The archive is limited to
4 MiB compressed and 8 MiB expanded. The date stays local. Only the selected
day's rates enter the register and its saved settings. A missing publication
leaves existing rates unchanged.

Versions 3 and later support an opt-in [history worker](market.md) using those
same fixed URLs. The browser requests coverage and current rates via
`/market`. Opening the transfer finder queries the local cache for the
exact source day. The user can still request an explicit lookup.

The same worker handles enabled EODHD mappings when the server environment
contains `Q2_EODHD_TOKEN`. Only the credential's presence is visible in
the browser. Listings are configured with revision-checked settings writes.
The downloads do not change the settings revision.

The offline table widget is SortableTable 1.5.0 from Max Poletto's jsutil
repository at revision `d6b94c1`. The JS file in `q2/web` is an unchanged
copy of `sortable-table/src/sortable-table.js` with the MIT license alongside.
Q2 supplies its own styles and a [scrolling register](snapshot.md#rendering-and-navigation)
that renders the rows around the viewport.

## Verification

The installed command and the module entry point have been exercised on
Linux with Python 3.14. The installed command opens and reopens a Quicken
backup, reader export and restored native file. A synthetic version 1 file
was upgraded, edited, backed up and restored with matching register rows,
linked entries and display settings. Browser checks use Chromium,
including an empty native file, a narrow viewport and a synthetic register
with 40,006 transactions. macOS and Windows still need platform testing.
