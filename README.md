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

## Deploy with Docker

One command starts PostgreSQL, the API and the dashboard (nginx, which also passes `/api` to the API):

```bash
cp .env.example .env        # set POSTGRES_PASSWORD; GREENLOGISTICS_DEMO_USERS=0 once real accounts exist
docker compose up -d --build
# open http://localhost:8080
```

The database lives in the `pgdata` volume, so plans, orders and accounts survive restarts and rebuilds. To add a real account:

```bash
docker compose exec api python -m db.users create --email ali@coop.my --name "Ali" --role dispatcher
```

For road distances, run the build commands under [Road distances and routing](#road-distances-and-routing) inside a new `./osrm` folder, set `GREENLOGISTICS_OSRM_URL=http://osrm:5000` in `.env`, and start with `docker compose --profile osrm up -d`. To put it on the internet, run it behind a reverse proxy with HTTPS, such as Caddy or your host's load balancer, pointed at port 8080.

## Data and the database

Everything lives in a database: farms, products, capacities, customers, vehicle types, hubs and orders. By default it is a SQLite file at `data/greenlogistics.db`, created on first start. Set `DATABASE_URL` to use PostgreSQL instead, for example `postgresql+psycopg://user:password@host/greenlogistics`. The schema is managed with Alembic and upgraded automatically when the API starts (`alembic upgrade head` does the same by hand).

On the first start the database is filled from `Dataset_Preliminary_Presentation_v10 (1).xlsx` in the repo root (or the workbook named in `GREENLOGISTICS_DATASET`), or from the made-up sample data in `data/sample/` if there is no workbook. After that you can load a workbook three ways:

- In the app: **Orders → Upload workbook**.
- From the command line: `python -m db.importer "path/to/workbook.xlsx"` (no path loads the sample data).
- Through the API: `POST /api/import` with the file.

Every sheet is checked before anything is replaced. Orders typed into the app are kept across imports and restarts. Keep the competition workbook out of git; `*.xlsx` is ignored.

The dashboard calls `http://127.0.0.1:8000` by default. To use another address, set `VITE_API_URL` in `frontend/.env`. To allow other dashboard addresses in the API, set `GREENLOGISTICS_ORIGINS` (comma separated).

## Accounts and roles

Everyone signs in. What each role sees:

| Role | Can |
| --- | --- |
| Dispatcher | Everything: today's dispatch, orders, customers, fleet, imports, accounts, route map and what-if |
| Farm manager | Their farm's loads and supply, plus the route map, what-if and orders (read only) |
| Hub operator | Their hub's trucks in and out, plus the route map, what-if and orders (read only) |
| Buyer | See and place orders for their own shop only |
| Driver | The runs on their truck |

On a fresh database the API adds one demo account per role, all with the password `greenlogistics` (dispatcher@demo.local, farm@demo.local, hub@demo.local, buyer@demo.local, driver@demo.local). **Before real use**, set `GREENLOGISTICS_DEMO_USERS=0`, create your own dispatcher with `python -m db.users create --email you@coop.my --name "Your name" --role dispatcher`, and turn the demo accounts off on the Accounts page. Passwords are stored as scrypt hashes; sign-in tokens last 7 days and only their SHA-256 is stored. After 8 wrong passwords in 15 minutes an email is locked for the rest of that window (`GREENLOGISTICS_LOGIN_MAX_FAILS`). A password reset or a turned-off account signs that person out everywhere.

## Running a day

Each person signs in and lands on the screen for their job.

| Who | Home screen | What they do there |
| --- | --- | --- |
| Dispatcher | Today's dispatch | Three steps: **Confirm orders**, **Plan the trucks** (each option shows its cost for today's orders, the cheapest is picked for you), **Send trucks out**. Runs from earlier plans that aren't finished stay on the board. **Print run sheet** prints the plan. |
| Farm manager | My farm | What to pack for each truck, product by product, and **What you can send**: set how many boxes of each product the farm can supply (0 when it's out). |
| Hub operator | My hub | Trucks coming in from farms and trucks going out to customers, when the plan uses hubs. |
| Buyer | My orders | Order for their own shop and cancel orders that aren't confirmed yet. |
| Driver | My runs | Start a run, open directions to each stop, and tap **Delivered** at each customer. Orders become **Delivered** stop by stop, and the run completes itself after the last stop. |

The dispatcher also keeps the **Customers** list (name, state and delivery point, picked on a map), takes orders for any customer, manages the **Fleet** and **Accounts** (including **Reset password** for someone who forgot theirs), and can compare options on the **Route map** and **What-if** pages. Everyone can change their own password under **My account**.

Orders move from **Waiting to confirm** to **Confirmed**, **On a truck plan**, **On the road** and **Delivered**. An order no farm can supply shows as **No supply**: confirm it again once a farm has stock, or cancel it. A cancel made by mistake can be undone with **Reopen**.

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
| `GET /api/dispatch/preview` | What each option would cost for the orders confirmed right now |
| `GET /api/runs/open` | Unfinished runs from every plan |
| `GET /api/site/today` | A farm's loads, or a hub's trucks in and out, on the latest plan |
| `GET/PATCH /api/farm/supply` | A farm's boxes per product it can send |
| `POST /api/auth/password` | Change your own password |
| `POST /api/import` | Upload a workbook (.xlsx) to replace the planning data |
| `POST /api/import/sample` | Go back to the sample data |
| `GET /api/imports` | Import history (dispatchers) |
