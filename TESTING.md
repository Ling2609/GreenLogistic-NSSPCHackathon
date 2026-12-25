# Testing

Every kind of test the project has, how to run it, and the latest results.

| Kind | What it checks | Where | Run it |
| --- | --- | --- | --- |
| Unit | Planning engine on its own: allocation, costs, milk runs, hubs, scenarios, route solvers, OSRM distances with a fake server | `tests/test_engine.py`, `test_hubs.py`, `test_routing.py` | `python -m pytest tests/test_engine.py tests/test_hubs.py tests/test_routing.py` |
| Integration | API and database together: imports, migrations, sign-in, orders, dispatch, driver stops, customers, farm supply, farm and hub views | `tests/test_api.py`, `test_db.py`, `test_auth.py`, `test_lifecycle.py`, `test_usability.py`, `test_operations.py` (days that go wrong, hub check-in, reports, forecast, upgrading an older database), `test_real_use.py` (delivery days, changing orders, data typed in, the first account, taps sent late by a phone), `test_every_week.py` (repeat orders, backup and restore), `test_billing.py` (boxes sent back, phone numbers, prices, statements) | `python -m pytest` |
| Security | Every endpoint against every role (and signed out), buyers limited to their own shop, no password hashes in answers, sign-in throttling, tampered tokens, SQL and script injection text, bad input, non-workbook uploads | `tests/test_security.py` | `python -m pytest tests/test_security.py` |
| Performance | Each screen answers within its time budget for one person; repeat plans come from the cache and are recomputed after a change | `tests/test_performance.py` | `python -m pytest tests/test_performance.py` |
| Load | Many people using the API at once, with realistic actions per role | `tests/load/load_test.py` | start the API, then `python tests/load/load_test.py --users 20 --seconds 30` |
| System / end-to-end | A whole working day in a real browser against a real API and database: buyer orders, dispatcher adds a customer, takes an order, confirms and plans, farm packs and changes supply, driver delivers stop by stop, dispatcher sees it delivered, password change and reset | `frontend/e2e/01-day.spec.js` | `cd frontend && npm run e2e` |
| End-to-end, at the door and the bill | A driver messages a shop and records boxes it sent back; delivery notes; a price corrected on a statement; a shop's own statement | `frontend/e2e/07-billing.spec.js` | `npm run e2e` |
| End-to-end, week after week | A repeat order added, paused and removed; driver, farm and hub screens in Bahasa Melayu on a phone; a backup downloaded and restored | `frontend/e2e/06-every-week.spec.js` | `npm run e2e` |
| End-to-end, exceptions and real use | A failed stop, undoing a plan, reports; setting up a farm and product, planning ahead, a driver finishing a run with the connection cut and the app reopened, order status visible on a phone | `frontend/e2e/04-exceptions.spec.js`, `05-real-use.spec.js` | `npm run e2e` |
| Responsive | Every role's screens on a phone (412 px) and a tablet (820 px): nothing wider than the screen, navigation reachable | `frontend/e2e/02-responsive.spec.js` | `npm run e2e` |
| Accessibility | axe-core audit (WCAG 2.1 A and AA) of every screen for every role; no serious or critical issues allowed. Keyboard-only sign-in | `frontend/e2e/03-accessibility.spec.js` | `npm run e2e` |
| Static checks | ESLint (React hooks rules included) and a production build | `frontend/eslint.config.js` | `cd frontend && npm run lint && npm run build` |
| Regression | All of the above on every pull request and every push to main | `.github/workflows/tests.yml` | GitHub Actions |

`npm run e2e` starts its own API on port 8765 with a fresh SQLite database and the sample data, and the built dashboard on port 4173. Set `PYTHON` to the Python that has `requirements.txt` installed.

## Latest results (25 December 2026)

| Kind | Result |
| --- | --- |
| Unit, integration, security, performance | 188 passed. The operations, real-use, every-week, billing and tester-findings tests also passed (103) on PostgreSQL 16 |
| Browser: all eight files | 44 passed, in two parallel groups |
| Exploratory testing | Five independent testers (driver on a phone, farm and hub, dispatcher, shop, edge cases) reported about 60 problems. The main ones are listed below, and their checks were repeated after the fixes |
| Random changes | Six people at once planning, cancelling, delivering and undoing at random: boxes on trucks and boxes delivered always matched the orders, with no server errors |
| Lint and build | Clean |
| Load (23 December, not repeated since): 20 people at once for 30 s, about 27 requests a second | 0 errors in 838 requests. p95 under 2 s for every request type, including Option C hub plans |
| Nightly backup script | Run against PostgreSQL 16: writes a readable copy, removes old ones only after that, and keeps the last good copy when the database can't be reached |
| First start | Setup code, first account and **Start empty** done once by hand in a browser |
| Not run | The Docker Compose stack itself, including Caddy: only its configuration was checked |
| Free hosting | The one-service setup on PostgreSQL 16, slowed to a tenth of a processor: first start 15 s, options for 54 orders priced in about 10 s, 195 MB of memory, and it recovers when the database drops its connections. Not yet deployed on Render or Neon |
| Backup and restore | The README's `pg_dump` and `pg_restore` options brought back every order and account |

## Problems the tests found, now fixed

| Found by | Problem | Fix |
| --- | --- | --- |
| Testers | Two dispatchers planning at the same moment put the same orders on two trucks, and two taps at once could lose one | Changes to orders, plans and runs happen one at a time, on SQLite and PostgreSQL |
| Testers | A tap sent late from a driver's phone could mark the wrong shop as delivered after the run had changed | Every stop has its own key; a tap for a stop that moved or went is refused and explained |
| Testers | A failed order that was planned again could be marked delivered by its old truck | A failed order leaves the old run |
| Testers | An order sent twice on a bad connection was added twice | The second copy is recognised |
| Testers | Importing a workbook could remove products and customers that delivered orders and statements still needed | They are kept |
| Testers | A bad cell in a workbook gave a vague error or a wrong plan | The message names the sheet, the row and what's wrong |
| Testers | A hub couldn't check in a truck whose driver never pressed Start, or say that fewer boxes came | Both are possible, and the dispatcher sees which orders are short |
| Testers | With a second plan, the board hid the first one's trucks | One card per plan |
| Replaying the testers' checks | A truck disappeared from the hub's page right after check-in when a newer plan existed, so missing boxes couldn't be reported | Runs finished in the last 12 hours stay |
| Replaying the testers' checks | The API could make a real plan with a "more demand" scenario, loading boxes nobody ordered | Refused |
| Security (role matrix) | Any signed-in person, including buyers and drivers, could list the workbook import history | Only dispatchers can |
| Accessibility | Small grey text (3.9:1) and the orange warning text (4.1:1) were below the 4.5:1 contrast minimum; the Fleet table used series colours for header text (2.8:1) | Darker text tokens (5.3:1 and 5.2:1); headers in text colour with a coloured dot |
| Accessibility | Two headings called "Accounts" on one page | The list is now "Everyone who can sign in" |
| Performance | A plan was never served from the cache on the first repeat, because the version was read before a pending reload | Data and version are read together after the reload |
| Load | Every new order rebuilt the whole planning dataset at once, so a burst of orders slowed everyone down | The rebuild waits until the next request that needs it, so a burst costs one rebuild |
| CI (end-to-end) | A request arriving while the data was reloading got the old data, so a customer just added was sometimes missing from the order form (failed about one run in two) | Reloads are counted; a request waits for a reload in progress, and a change made during a reload triggers one more. Two regression tests |
| End-to-end | After a driver's last stop, the run correctly moved to the completed list; the test assumed it stayed | Test fixed to expect it |
| End-to-end | When one truck of a split order failed to deliver, the order stayed "On the road" until the other truck arrived, so nobody was told | The failed boxes become their own "Not delivered" order at once |
| Self-test on a phone | Order status and **Try again** were off the right edge, and a finished run vanished without a word | Tables become cards on a phone; the driver is told the run is finished and what's next |
| End-to-end (phone) | Links in the phone menu had no name for a screen reader | Named in full |
| End-to-end (offline) | The saved app didn't open without signal, because the server's `Vary` header made the copy look like a different file | The copy is matched by address only |
| End-to-end (offline) | After the signal came back, the first try could fail and the next was 20 seconds away | Tries again every 8 seconds while something waits |
| Migration test | Undoing a migration on SQLite deleted the runs along with the old plans table | Columns are dropped in place |
| CI (end-to-end) | Typing a diesel price before the saved one had loaded mixed the two numbers, and **Save price** did nothing | The box opens once the saved price is in. Before: 4 to 8 of 60 quick saves lost; after: 0 of 120 |
| Accessibility | On a phone the harvest forecast scrolled sideways and a keyboard couldn't reach the hidden columns | The table becomes cards, like the others |
| End-to-end (slow test) | While someone had **What-if** open, every other page waited about 4 seconds instead of 20 ms | Comparisons take turns and share results, and the server switches between requests more often. Typical wait now 0.3 s, longest 0.8 s |
| End-to-end | A test closed the browser before the driver's last tap was sent, so the next person sometimes didn't see it | The test waits until everything is sent. The app itself keeps the tap on the phone and sends it later |
