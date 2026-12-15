# go-pond

Fish pond monitoring with an AI assistant. Ponds send water readings, fixed rules raise
alerts, and Claude explains what is probably happening and what to do, through a web
dashboard and Telegram.

> **Status: early.** The readings API, simulator and a basic dashboard work. Alerts, Telegram,
> Claude and the photo check are planned: see [docs/ROADMAP.md](docs/ROADMAP.md).
> All data shown today is simulated.

```
simulator (later: ESP32) --POST /readings--> FastAPI --> Postgres
                                                |
                                         Next.js dashboard
```

## Run it

You need Docker Desktop.

1. Copy `.env.example` to `.env` and change the two `change-me` values.
2. Run `docker compose up --build`
3. Open http://localhost:3000 (API docs: http://localhost:8000/docs)

Three demo tilapia ponds update every 5 seconds. One simulated day lasts 10 minutes.

To inject a problem:

```
docker compose stop simulator
docker compose run --rm simulator --incident oxygen_crash --pond 2
```

Incidents: `oxygen_crash`, `ammonia_spike`, `sensor_failure`. They build up over 5 minutes.

## Test it

Tests need a Postgres database named `gopond_test`. This starts a temporary one:

```
docker run --rm -d --name gopond-test -p 5432:5432 -e POSTGRES_USER=gopond -e POSTGRES_PASSWORD=test -e POSTGRES_DB=gopond_test postgres:16-alpine
cd backend
pip install -r requirements-dev.txt
pytest
```

Frontend: `cd frontend`, then `npm ci`, `npm run typecheck`, `npm run build`.

## Structure

| Folder | What it is |
|---|---|
| `backend/` | FastAPI, database models and migrations, tests |
| `frontend/` | Next.js dashboard |
| `simulator/` | Sends readings the way a device would |
| `data/` | Where downloaded datasets go (not committed) |
| `docs/` | Roadmap and design decisions |
