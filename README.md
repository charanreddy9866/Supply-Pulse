# SupplyPulse

[![CI](https://github.com/charanreddy9866/Supply-Pulse/actions/workflows/ci.yml/badge.svg)](https://github.com/charanreddy9866/Supply-Pulse/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Real-time supply tracking for homeless shelters and food pantries.** Stock changes come in from staff check-ins or from load-cell "smart bins". They flow through an event-driven pipeline, and the system predicts when each item will run out, raises alerts, and keeps a public "what we need right now" page for donors up to date.

### [▶ Live demo: supplypulse-demo.onrender.com](https://supplypulse-demo.onrender.com/)

<sub>Free hosting: the first load after a quiet period can take up to a minute while the server wakes up. Bin readings and staff activity in the demo are simulated. The donor page is at [/needs](https://supplypulse-demo.onrender.com/needs).</sub>

![Staff dashboard](docs/dashboard.png)

Shelters often find out they're out of blankets or hygiene kits only when someone asks for one, and donors rarely know what's actually needed. SupplyPulse makes stock levels visible as they change and predicts shortages before they happen.

## Features

- **Live dashboard.** Stock levels, status, daily usage and runout ETA for every item. It updates over WebSockets with no refresh.
- **Two ways to record stock.** Staff use one-tap check-in/check-out or a full stocktake. Smart bins weigh their contents and report over MQTT.
- **Sensor noise handling.** A rolling median ignores spikes (someone leaning on the bin), and a debounce only accepts a new count after several stable readings.
- **Runout forecasting.** An exponentially weighted daily burn rate (recent days count more). Restocks are ignored. Each forecast carries a confidence score.
- **Alerts.** `OUT_OF_STOCK`, `LOW_STOCK` and `RUNOUT_SOON`. There is one open alert per condition, and it resolves itself after a restock. Alerts are logged and can also go out by email.
- **AI insights.** A weekly operations report and a donor appeal post. Facts are computed in SQL first, and the LLM (OpenAI) only writes prose from them. Without an API key, a deterministic template is used.
- **Public needs page.** Most urgent items come first, and the page updates live as donations arrive.
- **Idempotent ingestion.** Every event carries an `event_id`, so retried MQTT or HTTP messages are never counted twice.

![Public donor page](docs/needs.png)

## Architecture

```mermaid
flowchart TB
    subgraph Inputs
        A[Staff app<br/>check-in / check-out]
        B[Smart bin<br/>ESP32 + HX711]
        C[Sensor simulator]
    end
    A -- HTTP --> I
    B -- MQTT --> M[(Mosquitto)] --> I
    C -- MQTT / HTTP --> I
    I[Ingestion<br/>FastAPI + MQTT<br/>median + debounce] -- stock.* --> R[[Redis Stream<br/>supplypulse:events]]
    R --> INV[Inventory<br/>source of truth]
    R --> F[Forecasting<br/>burn-ewma-v1]
    R --> AL[Alerts<br/>rule engine]
    INV -- inventory.updated --> R
    F -- forecast.updated --> R
    AL -- alert.* --> R
    INV & F & AL --> DB[(PostgreSQL)]
    R -- tail --> G[Gateway<br/>REST + WebSocket]
    DB --> G
    G --> W1[Staff dashboard]
    G --> W2[Donor needs page]
    G --> AI[AI insights<br/>OpenAI]
```

Each consumer service has its own **Redis consumer group**, so every service sees every event, and messages are acknowledged only after they're handled (at-least-once delivery). If a worker crashes, its unacknowledged messages are processed again on restart. Handlers are idempotent, so that's safe. The gateway tails the stream without a group so that every gateway instance can push every event to its own WebSocket clients.

| Event | Producer | Payload |
|---|---|---|
| `stock.adjusted` | ingestion | `item_id, delta, source, note` |
| `stock.measured` | ingestion (sensor / stocktake) | `item_id, qty, source, bin_id?` |
| `inventory.updated` | inventory | `item_id, name, qty, delta, min_threshold, target_qty` |
| `forecast.updated` | forecasting | `item_id, burn_rate_per_day, predicted_runout_at, confidence` |
| `alert.created` / `alert.resolved` | alerts | `alert_id, item_id, type, message` |

**Two run modes from the same code.** In dev mode, a single process uses an in-memory bus and SQLite. In stack mode (Docker Compose), Postgres, Redis Streams, Mosquitto and the gateway, ingestion and three workers each run in their own container.

## Quick start (dev mode, no Docker)

```bash
git clone https://github.com/charanreddy9866/Supply-Pulse.git
cd Supply-Pulse
pip install -e ".[dev,ai]"
cd web && npm install && npm run build && cd ..     # optional: builds the UI the server will serve

python -m supplypulse.seed --history               # 8 demo items, 3 bins, 14 days of usage
uvicorn supplypulse.apps:dev_app --port 8000       # API + services + UI in one process
```

Open http://localhost:8000 for the dashboard and http://localhost:8000/needs for the donor page. To make it move, start the simulator in another terminal:

```bash
python simulator/simulate.py --http http://localhost:8000
```

For UI development with hot reload, run `cd web && npm run dev` and open http://localhost:5173. It proxies to the backend on port 8000. API docs are at http://localhost:8000/docs.

## Live demo (Render, free)

The repo includes a one-container demo: [`Dockerfile.demo`](Dockerfile.demo) and a [`render.yaml`](render.yaml) blueprint. With `SP_DEMO_MODE=true`, the app seeds itself on startup and a background thread pushes simulated smart-bin readings through the real sensor pipeline. It also makes occasional staff check-outs and donation check-ins, so the dashboard, forecasts, alerts and donor page keep changing with no hardware attached.

It runs at **https://supplypulse-demo.onrender.com**. To deploy your own copy, use [![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/charanreddy9866/Supply-Pulse) (or in Render: **New → Blueprint →** select this repo **→ Apply**). The free tier sleeps after 15 minutes with no visitors, and the first request after that takes about a minute while it wakes up. Demo data resets on each restart.

## Full stack (Docker Compose)

```bash
cp .env.example .env                       # optionally add SP_OPENAI_API_KEY
docker compose up --build -d
docker compose run --rm seed               # demo data
docker compose --profile sim up simulator  # fake bins publishing over MQTT
```

The dashboard is at http://localhost:8080 and the API at http://localhost:8000/docs. The MQTT broker listens on port 1883 for real bins on your network.

## Build a real smart bin (~$15)

| Part | Notes |
|---|---|
| ESP32 dev board | Wi-Fi + MQTT |
| HX711 amplifier | 24-bit ADC for load cells |
| Load cell (bar or 4× half-bridge) | sized for the bin's full weight |

Wiring, calibration steps and the sketch are in [`firmware/smart_bin/`](firmware/smart_bin/smart_bin.ino). The bin reports raw grams. Tare weight and unit weight are stored server-side (`bins.tare_g`, `items.unit_weight_g`), so one firmware build works for any item. Register a bin with `POST /api/bins`.

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/ingest/adjust` | check-in / check-out `{item_id, delta, note?, event_id?}` |
| `POST` | `/ingest/count` | stocktake `{item_id, qty}` |
| `POST` | `/ingest/reading` | sensor reading over HTTP `{bin_id, weight_g}` |
| `GET` | `/api/items` · `/api/items/{id}` · `/api/items/{id}/events` | stock, status, forecast, history |
| `POST` | `/api/items` · `/api/bins` | register items and bins |
| `GET` | `/api/alerts?active=true` | alerts |
| `GET` | `/api/needs` | public, urgency-ranked needs |
| `GET` | `/api/insights/weekly` · `/api/insights/donor-appeal` | AI report / appeal |
| `WS` | `/ws` | snapshot on connect, then live events |

## Design notes

- **Forecast confidence gates alerts.** With less than a day of history, extrapolating a few minutes of activity gives absurd rates, so the forecaster reports low confidence and `RUNOUT_SOON` is suppressed below `SP_MIN_FORECAST_CONFIDENCE`.
- **Restocks don't hide usage.** Only negative deltas count toward the burn rate, so a big donation doesn't make demand look lower.
- **The LLM never invents numbers.** It receives a JSON summary built with SQL and is instructed to use only those figures. If the call fails, the template is used instead.
- **Stock never goes negative.** Over-withdrawals are clamped, and the recorded delta reflects what actually changed.

## Project layout

```
supplypulse/
  apps.py              # ASGI apps: dev_app, gateway_app, ingestion_app
  bus.py               # InMemoryBus / RedisStreamBus (consumer groups, ack, redelivery)
  events.py            # event envelope + types
  db.py                # SQLAlchemy models
  queries.py           # read models (status, needs, usage summary)
  ingestion/           # HTTP API, MQTT listener, sensor smoothing
  services/            # inventory, forecasting, alerts, insights
  gateway/             # REST + WebSocket hub
  worker.py            # runs a service against Redis
  seed.py              # demo data with realistic history
simulator/             # noisy smart-bin simulator (MQTT or HTTP)
firmware/smart_bin/    # ESP32 + HX711 Arduino sketch
web/                   # React + TypeScript (Vite): dashboard + donor page
tests/                 # unit, end-to-end, and real-Redis bus tests
```

## Tests

```bash
pytest -q    # Redis bus tests run if Redis is reachable at SP_TEST_REDIS_URL (default localhost:6379/15)
```

CI (GitHub Actions) runs the backend tests against a Redis service, builds the web app, and validates the Compose file.

## Roadmap

- Seasonal model (Prophet) once there are a few months of history: cold nights drive blanket demand
- Weather-aware forecasting for blankets and water
- Auth and roles for staff, plus a mobile-first check-out screen with barcode scanning
- Multi-site support for organizations with several locations

## Author

Built by **Charan Reddy Katta**, [LinkedIn](https://www.linkedin.com/in/charanreddykatta/) · [charanreddy9866.github.io](https://charanreddy9866.github.io)

## License

MIT
