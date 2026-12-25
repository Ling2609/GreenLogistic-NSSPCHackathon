# Sample dataset

Made-up data so the app runs on a fresh clone. It is **not** the competition dataset, and its numbers (capacities, vehicle costs) are illustrative.

The files mirror the competition workbook's sheets and columns:

| File | Workbook sheet | Columns |
| --- | --- | --- |
| farms.csv | Farms | farm_id, farm_name, location_id, lat, lon, state |
| products.csv | Products | sku_id, sku_name, cold_required, shelf_life_cold_h, shelf_life_ambient_h, spoilage_rate_per_h_after_limit, price_rm (optional, for a box) |
| farm_products.csv | Farm_Products | farm_id, sku_id, daily_capacity_boxes |
| customers.csv | Customers | customer_id, customer_name (optional), lat, lon, state, phone (optional, not in the sample) |
| demand.csv | Demand | customer_id, sku_id, weekly_demand_mean_boxes, cold_storage_requested, max_lead_time_h |
| hubs.csv | Hubs (optional) | hub_id, hub_name, lat, lon, state, capacity_boxes (per week), fixed_cost_rm (per week), handling_rm_per_box, cold, dwell_h, kind (collection or distribution) |
| vehicles.csv | Vehicles | vehicle_type_id, vehicle_name, cold, capacity_boxes, avg_speed_kmph, fuel_l_per_km, fixed_cost_per_trip_rm, maintenance_rm_per_km |

The API uses the real workbook when it is present (or when `GREENLOGISTICS_DATASET` points to it) and falls back to these files otherwise.

The planner treats `daily_capacity_boxes` as the supply a farm can send in one planning period, and `weekly_demand_mean_boxes` as the order for that period. The sample capacities are set so the normal week (S0) is fully served and the peak and supply shock scenarios run short.

The competition workbook has no Hubs sheet. Add one with the columns above to use your own candidate sites; without it the planner suggests one hub per region at the demand-weighted centre.
