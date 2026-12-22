# Local launch

Run `python3 -m q2 [file]` from the checkout or install the console command
with `python3 -m pip install .`. Q2 reads the file before accepting requests.
The only remembered state is the resolved path of a successfully opened file
in `~/.config/q2/last-file`. This is a local, single-user application.

The server binds an OS-selected loopback port. Its only data route serves a
precompressed [snapshot](snapshot.md) with a random authorization token.
The browser gets the token via a URL fragment. Requests must use the correct
host and port, with the same origin if specified. All assets are local and
responses disallow caching. The server does not log requests. Keep the private
link printed with `--no-browser` or on browser launch failure out of shared logs.
Ctrl-C closes the server. Close the tab to discard its loaded data.

The offline table widget is SortableTable 1.5.0 from Max Poletto's jsutil
repository at revision `d6b94c1`. The JS file in `q2/web` is an unchanged
copy of `sortable-table/src/sortable-table.js` with the MIT license alongside.
Q2 supplies its own styles and a [scrolling register](snapshot.md#rendering-and-navigation)
that renders the rows around the viewport.

## Verification

The installed command and the module entry point have been exercised on
Linux with Python 3.14. The installed command opens and reopens a Quicken
backup, reader export and restored native file. Browser checks use Chromium,
including an empty native file, a narrow viewport and a synthetic register
with 40,006 transactions. macOS and Windows still need platform testing.
