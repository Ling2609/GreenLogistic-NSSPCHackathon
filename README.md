# GreenLogistics

Plans farm-to-customer vegetable deliveries in Malaysia and compares distribution options on cost, trucks, CO2, spoilage and on-time delivery.

- **Option A, direct shipping:** each farm sends its own trucks to each customer.
- **Option B, regional milk runs:** one truck per farm, region and cold chain visits several customers in a loop.
- **Option C, hubs:** farms near a *collection centre* pool their produce there, and shared trucks run the regional loops from it. *Distribution hubs* near customers take full trucks from the farms and send local vans out. The planner picks which candidate hubs to open (greedy facility location: keep opening the hub that saves the most money, counting its weekly fixed cost and handling per box) and never opens one that doesn't pay. Any order line that would arrive late through a hub goes direct instead.

The planner allocates every order line to the nearest farm that grows the product and has supply left, puts cold products on refrigerated trucks, picks the vehicle size, and costs each trip from the Vehicles sheet (fixed cost, diesel, maintenance). Preset scenarios cover a normal week, a +30% demand peak, supply shocks at each growing area, heavy traffic and fresh deliveries six days a week. All costs are per week: with several deliveries a week, one delivery day is planned and multiplied.

On the sample data, hubs don't pay with one big delivery a week, but with six deliveries a week the Cameron Highlands collection centre saves about RM 7,400 a week over Option B, because the two Cameron farms stop sending half-empty trucks separately. Every number can also be adjusted on the What-if page.

## Run it

```bash
# API (from the repo root)
python -m pip install -r requirements.txt
uvicorn main:app --reload        # http://127.0.0.1:8000, docs at /docs

# Dashboard (in another terminal)
cd frontend
npm install
npm run dev                      # http://localhost:5173
```

## Host it for free

[Render](https://render.com/docs/free) runs the app and [Neon](https://neon.com/docs/introduction/plans) keeps the database, both on their free plans. `render.yaml` holds the settings.

1. Sign up at [neon.com](https://neon.com) and create a project. Pick Singapore if it is offered. Press **Connect** and copy the connection string, which starts with `postgresql://`. It contains the password, so don't share it.
2. Open [this link](https://render.com/deploy?repo=https://github.com/Ling2609/GreenLogistic-NSSPCHackathon), sign up, and paste the string as `DATABASE_URL`. Press **Apply** and wait for the first build.
3. On Render, open the service's **Logs** and find the setup code. Open the app's address and create your dispatcher account with it.
4. On **Setup**, press **Start empty**, or keep the sample data to show people around.

What free means (checked December 2026):

- The app sleeps after 15 minutes without visitors, and the next person waits about a minute. Drivers who have opened the app before can still use **My runs** meanwhile.
- It gets a tenth of a processor. Planning a day of 54 orders takes about 10 seconds at that speed, and **What-if** a minute or more.
- Neon keeps 1 GB and can go back 6 hours. That isn't a backup, so press **Download backup** on **Setup** each week. **Today's dispatch** reminds you when the last one is over a week old.
- Render advises against free services for production. It suits a demo or a trial with one co-op. For daily work, use a server that stays on, with the Docker setup below.

## Deploy with Docker

One command starts PostgreSQL, the API and the dashboard (nginx, which also passes `/api` to the API):

```bash
cp .env.example .env        # set POSTGRES_PASSWORD to something long and random
docker compose up -d --build
docker compose logs api     # shows your setup code
# open http://localhost:8080 and create your dispatcher account with that code
```

The database lives in the `pgdata` volume, so plans, orders and accounts survive restarts and rebuilds. Add the others on the **Accounts** page, or from the command line:

```bash
docker compose exec api python -m db.users create --email ali@coop.my --name "Ali" --role dispatcher
```

For road distances, run the build commands under [Road distances and routing](#road-distances-and-routing) inside a new `./osrm` folder, set `GREENLOGISTICS_OSRM_URL=http://osrm:5000` in `.env`, and start with `docker compose --profile osrm up -d`.

If you ran an earlier version without a `.env`, its database password is `greenlogistics`: put that in `POSTGRES_PASSWORD`, because the password is set only when the database is first created.

### HTTPS

Phones only install the app and open it without signal over HTTPS. On a server with a public address, point your domain at it, open ports 80 and 443, and set these in `.env`:

```bash
COMPOSE_PROFILES=https
DOMAIN=deliveries.example.my
WEB_PORT=127.0.0.1:8080     # so nobody reaches the unencrypted port from outside
```

`docker compose up -d` then starts Caddy, which gets a free certificate and renews it. If your host already gives you HTTPS, leave these out and point it at port 8080.

### Back up and restore

**Setup** has **Download backup** and **Restore a backup**, for any database. The file holds everything, including names, email addresses and password hashes, so keep it private. Restoring replaces everything, downloads what was there first, and signs everyone out. It also moves the app to another host: download there, restore here.

With Docker there are nightly copies too. Everything is in the PostgreSQL database. The `backup` service saves a copy to `./backups` when it starts and every night at 2 am Malaysia time, and keeps 14 days (`BACKUP_KEEP_DAYS`). `docker compose logs backup` shows the last one. Copy that folder to another machine regularly: a backup on the same disk doesn't survive the disk.

To restore, stop the API, load the file, and start it again:

```bash
docker compose stop api
docker compose exec -T db pg_restore -U greenlogistics -d greenlogistics --clean --if-exists < backups/greenlogistics-2026-12-23.dump
docker compose start api
```

### Before the first real day

1. Set a strong `POSTGRES_PASSWORD` in `.env`, start, and create your dispatcher account with the setup code.
2. On **Setup**, press **Start empty** to remove the sample data, then add your farms, products and what each farm can send a day. Check the vehicle costs and the diesel price. Or upload a workbook instead.
3. Add your shops on **Customers**, and your real trucks on **Fleet**.
4. Add everyone on **Accounts**, and give each truck its driver on **Fleet**.
5. Turn on HTTPS, have each driver open the app once on their phone with signal, and check that `./backups` has a file.

## Data and the database

Everything lives in a database: farms, products, capacities, customers, vehicle types, hubs and orders. By default it is a SQLite file at `data/greenlogistics.db`, created on first start. Set `DATABASE_URL` to use PostgreSQL instead, for example `postgresql+psycopg://user:password@host/greenlogistics`. The schema is managed with Alembic and upgraded automatically when the API starts (`alembic upgrade head` does the same by hand).

On the first start the database is filled from `Dataset_Preliminary_Presentation_v10 (1).xlsx` in the repo root (or the workbook named in `GREENLOGISTICS_DATASET`), or from the made-up sample data in `data/sample/` if there is no workbook. After that you can load a workbook three ways:

- In the app: **Setup** or **Orders**, then **Upload workbook**.
- From the command line: `python -m db.importer "path/to/workbook.xlsx"` (no path loads the sample data).
- Through the API: `POST /api/import` with the file.

Every sheet is checked before anything is replaced. Orders typed into the app and orders already delivered are kept across imports and restarts. An import waits until no truck is planned or on the road, so a run never loses its orders. Keep the competition workbook out of git; `*.xlsx` is ignored.

The dashboard calls `http://127.0.0.1:8000` by default. To use another address, set `VITE_API_URL` in `frontend/.env`. To allow other dashboard addresses in the API, set `GREENLOGISTICS_ORIGINS` (comma separated).

## Accounts and roles

Everyone signs in. What each role sees:

| Role | Can |
| --- | --- |
| Dispatcher | Everything: today's dispatch, orders, customers, fleet, imports, accounts, route map and what-if |
| Farm manager | Their farm's loads and supply, plus the route map, what-if and orders (read only) |
| Hub operator | Their hub's trucks in and out, plus the route map, what-if and orders (read only) |
| Buyer | See and place orders for their own shop only, and see its monthly statement |
| Driver | The runs on their truck |

Started by hand (not with Docker), the API adds one demo account per role on a fresh database, all with the password `greenlogistics` (dispatcher@demo.local, farm@demo.local, hub@demo.local, buyer@demo.local, driver@demo.local). **Before real use**, set `GREENLOGISTICS_DEMO_USERS=0`, which Docker does by default. That turns off any demo accounts and signs them out. While there is no dispatcher, the server prints a new setup code at each start, and the sign-in page asks for it to create the first one. Passwords are stored as scrypt hashes; sign-in tokens last 7 days and only their SHA-256 is stored. After 8 wrong passwords in 15 minutes an email is locked for the rest of that window (`GREENLOGISTICS_LOGIN_MAX_FAILS`). A password reset or a turned-off account signs that person out everywhere.

## Running a day

Each person signs in and lands on the screen for their job.

| Who | Home screen | What they do there |
| --- | --- | --- |
| Dispatcher | Today's dispatch | Three steps: **Confirm orders**, **Plan the trucks** (each option shows its cost for today's orders, the cheapest is picked for you), **Send trucks out**. Any run can be moved to another truck, and a plan can be undone until its first truck leaves. Each plan has its own card, and runs that aren't finished stay on the board. When a driver phones in instead of using the app, open **Stops** on the run and record each hand-over for them. **Print run sheet** prints the plan. |
| Farm manager | My farm | What to pack for each truck, product by product, and **What you can send**: set how many boxes of each product the farm can supply a day (0 when it's out). **What to harvest next week** estimates the farm's share of coming orders. |
| Hub operator | My hub | Trucks coming in from farms and trucks going out to customers, when the plan uses hubs. Tap **Boxes received** when a truck arrives and **Loaded, send out** when one leaves; a delivery can't leave before its boxes have arrived. A truck can be checked in even if its driver never pressed Start. **Fewer boxes arrived?** reports missing ones: they come off the last deliveries, and the dispatcher sees which orders are short. |
| Buyer | My orders | Order for their own shop, see which truck an order is on and when to expect it, order the same again, and cancel orders that aren't confirmed yet. |
| Driver | My runs | Start a run, open directions to each stop, and tap **Delivered** at each customer, adding who received it if needed, or give a reason when it couldn't be delivered. Orders become **Delivered** stop by stop, and the run completes itself after the last stop. |

**Setup** holds the farms and what they can send a day, products and how long they keep, vehicle costs, hubs, and the diesel price every plan uses. The dispatcher also keeps the **Customers** list (name, state and delivery point, picked on a map), takes orders for any customer, manages the **Fleet** and **Accounts** (including **Reset password** for someone who forgot theirs), and can compare options on the **Route map** and **What-if** pages. Everyone can change their own password under **My account**.

Orders move from **Waiting to confirm** to **Confirmed**, **On a truck plan**, **On the road** and **Delivered**. An order no farm can supply shows as **No supply**, and one the driver couldn't hand over as **Not delivered** with the reason: confirm it again, or cancel it. **Change** edits the boxes, day, lead time or cold chain until the order is on a truck plan; buyers can until it's confirmed. When only part of an order is supplied or delivered, the rest becomes its own order. Cancelling an order that is on a truck takes its boxes off the truck and the farm's packing list. A cancel made by mistake can be undone with **Reopen**.

### Orders for a later day

An order can carry a **delivery day**. It is the day its truck leaves, and the order stays off every plan before that day. Orders without one go on the next plan. On **Today's dispatch**, pick another day under **Trucks leave on** to plan ahead. Each day has its own farm supply. An order whose day has passed shows as **Overdue** and goes on the next plan.

### Orders that repeat

In the order form, pick days under **Repeat every week on** and the order joins the list by itself, 2 days ahead, on those days. The dispatcher still confirms each one. Under **Repeat orders**, pause, restart or remove it; orders already on the list stay. Buyers can do this for their own shop. Orders are added when someone opens the app; days on which nobody did are skipped, not added late.

### At the shop's door

Add a shop's phone number on **Customers**, and its driver gets **Call** and **WhatsApp** buttons. The WhatsApp message is filled in with the arrival time, and the driver presses send. When a shop sends some boxes back, the driver enters how many of each product and why, and delivers the rest. The boxes that came back become their own "Not delivered" order, for the dispatcher to send again or cancel.

### Prices, delivery notes and statements

Set a price a box under **Setup**, **Products**. An order keeps the price from when it was placed. If a product had no price yet, its orders get the first one you set. **Statements** adds up what each shop received in a month, without the boxes sent back. Change the price of a single line there if you agreed something else. Print it or save it as a PDF, send the total by WhatsApp, or download every line as CSV. Shops see their own under **My statement**. A statement is not a tax invoice or an LHDN e-invoice.

**Delivery notes** on **Today's dispatch** prints one page per stop for the shop to sign. Your co-op's name, address and bank details for these papers are on **Setup**.

A workbook may have a `price_rm` column on Products and a `phone` column on Customers. Without them, shops and products that keep the same ID and name keep their phone number and price.

### Bahasa Melayu

Drivers, farm managers and hub operators can pick **Bahasa Melayu** on the sign-in page or under **My account**. It covers signing in, the menu, **My runs**, **My farm**, **My hub** and **My account**. The other pages, and most error messages from the server, are in English. The wording is in `frontend/src/ms.js` and hasn't been checked by a native speaker yet.

### Drivers without signal

**My runs** keeps working without a connection. The runs and every tap are kept on the phone, marked with the time they happened, and sent in order once there is signal. A notice shows how many are waiting. The app has to be opened once with signal first, over HTTPS (or localhost). If the server refuses an update, for example because the dispatcher already closed the run, the driver is told which one.

### Which truck leaves first

Runs are listed in the order they should leave. **Leave within** is how long a run can wait before a stop misses its lead time or a product passes its shelf life, so lettuce for a far shop goes before cabbage for a near one. Trucks are shared out in that order, by driving hours. A truck does one run at a time, and the board warns when a truck will be back too late for its next run.

Farm supply counts per day (Malaysia time): a second plan for the same day only uses what the first one left.

## Reports and forecast

**Reports** (dispatchers) adds up every plan whose runs are all finished: boxes delivered and turned away, on-time deliveries from the real departure and hand-over times, cost and CO2 per week, and the saving against direct shipping for the same orders. Costs and distances are the planned ones, not fuel receipts. **Deliveries (CSV)** downloads every hand-over with its time, truck, receiver and reason.

**Expected orders** averages the last four weeks, with the newest counting most, and can add a festive-week bump. It splits each product over the farms by how much they can send.

What-if plans use the current week: open orders plus those delivered in the last 7 days.

## Road distances and routing

**Distances.** Out of the box, road distance is the straight-line distance times 1.3 for detours. For real road distances, run an [OSRM](https://project-osrm.org) server with the Malaysia extract and point the API at it:

```bash
# one-off: build the routing data (about 10 minutes)
wget https://download.geofabrik.de/asia/malaysia-singapore-brunei-latest.osm.pbf
docker run -t -v "$PWD:/data" ghcr.io/project-osrm/osrm-backend osrm-extract -p /opt/car.lua /data/malaysia-singapore-brunei-latest.osm.pbf
docker run -t -v "$PWD:/data" ghcr.io/project-osrm/osrm-backend osrm-partition /data/malaysia-singapore-brunei-latest.osrm
docker run -t -v "$PWD:/data" ghcr.io/project-osrm/osrm-backend osrm-customize /data/malaysia-singapore-brunei-latest.osrm
docker run -d -p 5000:5000 -v "$PWD:/data" ghcr.io/project-osrm/osrm-backend osrm-routed --algorithm mld /data/malaysia-singapore-brunei-latest.osrm

GREENLOGISTICS_OSRM_URL=http://localhost:5000 uvicorn main:app --reload --port 8000
```

The API fetches one distance matrix for every farm, customer and hub when the data loads, and again only when new places appear. If OSRM can't be reached, it logs a warning and keeps the estimate. `/api/status` and the What-if page say which one is in use.

**Routes.** Which customers share a truck, and in what order, is solved with [Google OR-Tools](https://developers.google.com/optimization/routing) when it's installed: it minimises the real trip cost (fixed cost per truck plus diesel and maintenance per km) with truck capacity and each order's lead time. The simple nearest-stop plan is always built too, and the cheaper of the two is kept, so a plan never gets worse. On the sample data this saves about 0.5% on milk runs; savings grow with more stops per region. Set `GREENLOGISTICS_SOLVER=greedy` to use only the nearest-stop plan, or `GREENLOGISTICS_SOLVER_SECONDS` (default 1) to cap the search time per route group.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest                                   # unit, integration, security, performance
cd frontend && npm run lint && npm run build
npx playwright install chromium && npm run e2e     # browser: a whole day, phone and tablet, accessibility
```

[TESTING.md](TESTING.md) lists every kind of test, how to run the load test, and the latest results. GitHub Actions runs all of them on every pull request.

## Layout

| Path | What it is |
| --- | --- |
| `engine/` | Planning engine: data loading, farm allocation, Options A, B and C, hub selection, trip costs, scenarios |
| `main.py` | FastAPI app over the engine |
| `db/` | SQLAlchemy models, database setup, workbook importer |
| `migrations/` | Alembic schema migrations |
| `frontend/` | React dashboard: dispatch map, orders, fleet, what-if simulations |
| `data/sample/` | Made-up dataset with the same sheets as the competition workbook |
| `tests/` | Engine and API tests |

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | For the host's health check; doesn't touch the database |
| `GET /api/status` | Whether data loaded, and from where |
| `GET /api/scenarios` | Preset scenarios and options |
| `GET /api/catalog` | Products, customers, regions, farms, vehicle types |
| `GET /api/plan?option=B&scenario=S0` | Full plan with routes, stops, KPIs and unserved orders. Accepts `demand_mult`, `time_mult`, `fuel_price_rm`, `yield_shock`, `deliveries_per_week` overrides, and `hubs=H_CH,H_KV` to fix Option C's hubs |
| `GET /api/compare?scenario=S0` | KPIs for every option side by side, same overrides |
| `GET /api/compare/all` | Every preset scenario compared |
| `GET /api/sweep?param=deliveries_per_week` | Every option re-planned across a range of one setting (`deliveries_per_week`, `demand_mult`, `fuel_price_rm`, `time_mult`), for the trend charts |
| `GET /api/orders` | Order lines in use |
| `POST /api/orders/new` | Save an order line (customer, product, boxes, cold chain, lead time). Coordinates are only needed for a customer the system doesn't know |
| `GET/POST /api/customers`, `PATCH /api/customers/{id}` | Customer list with open orders; add or edit a customer (name, state, delivery point) |
| `PATCH /api/orders/{id}/details` | Change an order's boxes, delivery day, lead time or cold chain |
| `GET /api/dispatch/preview?day=2026-12-25` | What each option would cost for the confirmed orders due that day |
| `GET/POST /api/setup/{farms,products,hubs,vehicle-types}`, `PUT .../{id}` | Farms, products, hubs and vehicle costs (vehicle types can only be changed) |
| `GET/PUT /api/settings` | The diesel price, and what is printed on delivery notes and statements |
| `GET/POST /api/repeat-orders`, `PATCH/DELETE /api/repeat-orders/{id}` | Orders that repeat on chosen weekdays (0 is Monday) |
| `GET /api/backup`, `POST /api/restore` | Everything in one file; put it back (`confirm=RESTORE`) |
| `POST /api/auth/setup` | Create the first dispatcher, with the setup code from the server log |
| `POST /api/import/blank` | Remove all planning data to start empty (`{"confirm": "CLEAR"}`) |
| `DELETE /api/dispatch/{id}` | Undo a plan before any truck leaves |
| `POST /api/dispatch/{id}/send` | Send out every run that can leave, with the reason for each that can't |
| `PUT /api/runs/{id}/truck` | Move a planned run to another truck |
| `GET /api/statements?month=2026-12`, `.../{customer_id}`, `.../mine`, `GET /api/statements.csv` | What each shop received in a month, and what it comes to |
| `PUT /api/orders/{id}/price` | Change the price of one order |
| `POST /api/runs/{id}/stops/{n}/delivered`, `.../failed` | Hand over a stop (`received_by` optional; `returned` boxes per product with a `reason`), or say why it failed (`reason`) |
| `GET /api/reports/results?weeks=4`, `GET /api/reports/deliveries.csv` | Results of finished plans; every hand-over as CSV |
| `GET /api/forecast?extra_pct=20` | Expected orders for the next 7 days, per product and farm |
| `GET /api/dispatch/open` | Every plan with unfinished runs, then today's finished ones |
| `POST /api/runs/{id}/missing` | Boxes a truck should have brought to a hub but didn't (`missing` per product, `reason`) |
| `DELETE /api/trucks/{id}`, `/api/customers/{id}`, `/api/setup/{kind}/{id}` | Remove something nothing depends on |
| `GET /api/runs/open` | Unfinished runs from every plan |
| `GET /api/site/today` | A farm's loads, or a hub's trucks in and out, on the latest plan |
| `GET/PATCH /api/farm/supply` | A farm's boxes per product it can send |
| `POST /api/auth/password` | Change your own password |
| `POST /api/import` | Upload a workbook (.xlsx) to replace the planning data |
| `POST /api/import/sample` | Go back to the sample data |
| `GET /api/imports` | Import history (dispatchers) |
