# GreenLogistics

Plans farm-to-customer vegetable deliveries in Malaysia and compares distribution options on cost, trucks, CO2, spoilage and on-time delivery.

- **Option A, direct shipping:** each farm sends its own trucks to each customer.
- **Option B, regional milk runs:** one truck per farm, region and cold chain visits several customers in a loop.

The planner allocates every order line to the nearest farm that grows the product and has supply left, puts cold products on refrigerated trucks, picks the vehicle size, and costs each trip from the Vehicles sheet (fixed cost, diesel, maintenance). Preset scenarios cover a normal week, a +30% demand peak, supply shocks at each growing area and heavy traffic. Every number can also be adjusted on the What-if page.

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
| `engine/` | Planning engine: data loading, farm allocation, Options A and B, trip costs, scenarios |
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
| `GET /api/plan?option=B&scenario=S0` | Full plan with routes, stops, KPIs and unserved orders. Accepts `demand_mult`, `time_mult`, `fuel_price_rm`, `yield_shock` overrides |
| `GET /api/compare?scenario=S0` | KPIs for every option side by side, same overrides |
| `GET /api/compare/all` | Every preset scenario compared |
| `GET /api/orders` | Order lines in use |
| `POST /api/orders/new` | Add an order line (customer, product, boxes, location, cold chain, lead time) |

Added orders live in memory until the API restarts. Saving them in a database is the next step.
