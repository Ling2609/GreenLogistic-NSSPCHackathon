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

The API reads `Dataset_Preliminary_Presentation_v10 (1).xlsx` from the repo root, or the workbook named in `GREENLOGISTICS_DATASET`. Without it, the API uses the made-up sample data in `data/sample/` (see its README for the sheets and columns), so the app still runs. `GET /api/status` shows which data is loaded. Keep the competition workbook out of git; `*.xlsx` is ignored.

The dashboard calls `http://127.0.0.1:8000` by default. To use another address, set `VITE_API_URL` in `frontend/.env`. To allow other dashboard addresses in the API, set `GREENLOGISTICS_ORIGINS` (comma separated).

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
cd frontend && npm run lint && npm run build
```

## Layout

| Path | What it is |
| --- | --- |
| `engine/` | Planning engine: data loading, farm allocation, Options A, B and C, hub selection, trip costs, scenarios |
| `main.py` | FastAPI app over the engine |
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
| `GET /api/orders` | Order lines in use |
| `POST /api/orders/new` | Add an order line (customer, product, boxes, location, cold chain, lead time) |

Added orders live in memory until the API restarts. Saving them in a database is the next step.
