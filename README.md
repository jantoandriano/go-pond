# go-pond

Fish pond monitoring with an AI assistant. Ponds send water readings, fixed rules raise
alerts, and Claude explains what is probably happening and what to do, through a web
dashboard and Telegram.

> **Status: early.** The readings API, dashboard and history charts work. Alerts, Telegram,
> Claude and the photo check are planned: see [docs/ROADMAP.md](docs/ROADMAP.md).
> Ponds 1 to 3 are simulated. Pond 4 replays real readings from 2021. Nothing is live yet.

```
simulator, replay (later: ESP32) --POST /readings--> FastAPI --> Postgres
                                                        |
                                                 Next.js dashboard
```

## Run it

You need Docker Desktop.

1. Copy `.env.example` to `.env` and change the two `change-me` values.
2. Run `docker compose up --build`
3. Open http://localhost:3000 (API docs: http://localhost:8000/docs)

Click a pond's name to see its charts for the last 24 hours or 7 days.

- **Ponds 1 to 3 (simulated tilapia):** update every 5 seconds. One simulated day lasts 10 minutes,
  so their charts show many "days" per real day.
- **Pond 4 (replayed catfish):** real sensor readings from Nigeria, July 2021, one per minute. They
  keep their clock time but get a new date, and the dashboard shows the original time. The first
  start takes a minute or two to load the past 7 days. Set `REPLAY_TZ` in `.env` to your time zone.

[data/README.md](data/README.md) explains where the data comes from, its limits, and why two other
published datasets were rejected.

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
| `simulator/` | Sends simulated and replayed readings the way a device would |
| `data/` | Dataset notes, and where full downloads go (not committed) |
| `docs/` | Roadmap and design decisions |
