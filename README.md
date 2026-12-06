# GreenLogistics

Milk-run dispatch planner for farm-to-retail vegetable deliveries.

## Run it

```bash
# API (from the repo root)
python -m pip install -r requirements.txt
uvicorn main:app --reload        # http://127.0.0.1:8000

# Dashboard (in another terminal)
cd frontend
npm install
npm run dev                      # http://localhost:5173
```

The API reads `Dataset_Preliminary_Presentation_v10 (1).xlsx` from the repo root, or the workbook named in `GREENLOGISTICS_DATASET`. Without it, the API uses the made-up sample data in `data/sample/` so the app still runs. `GET /api/status` shows which data is loaded.

The dashboard calls `http://127.0.0.1:8000` by default. To use another address, set `VITE_API_URL` in `frontend/.env`.
