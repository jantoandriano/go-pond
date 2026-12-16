# go-pond

Fish pond monitoring with an AI assistant. Ponds send water readings, fixed rules raise
alerts, and Claude explains what is probably happening and what to do, through a web
dashboard and Telegram.

> **Status: early.** Readings, history charts, alerts, Telegram messages and AI explanations work.
> Simulated devices and the photo check are planned: see [docs/ROADMAP.md](docs/ROADMAP.md).
> Ponds 1 to 3 are simulated. Pond 4 replays real readings from 2021. Nothing is live yet.

```
simulator, replay (later: ESP32) --POST /readings--> FastAPI --> Postgres
                                                        |
                              Next.js dashboard, alert rules, Telegram bot, Claude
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
An alert appears on the dashboard about 10 minutes after you start one, because the rules ignore
short spikes. To end it, press Ctrl+C and run `docker compose start simulator`. The alert closes
after 10 to 20 minutes of normal readings.

## Alerts

Fixed rules check every pond every 30 seconds. [docs/THRESHOLDS.md](docs/THRESHOLDS.md) gives the
source of each limit. Each problem gets one alert, which then only changes if it becomes critical or
ends. Alerts keep working when Telegram is unavailable.

### Telegram (optional)

1. In Telegram, send `/newbot` to [@BotFather](https://t.me/BotFather) and copy the token.
2. Put it in `.env` as `TELEGRAM_BOT_TOKEN`, then run `docker compose up --detach telegram`
3. Run `docker compose exec telegram python -m app.telegram link`
4. Open the link it prints on your phone within 10 minutes and press Start.

Repeat steps 3 and 4 for each person. The bot ignores everyone else. To stop getting messages, block
the bot.

## AI explanations

After an alert has been sent, Claude adds possible causes and what to do next. The fixed rules
decide what is a problem, never Claude. If Claude fails, the alert is simply not explained.

**The advice comes from Claude's general knowledge, not from checked sources, and every explanation
says so.** Our code reduces the risk, but cannot tell whether the advice is right:

- Claude only gets facts from the database, plus a list of what is not known.
- Steps come from a short fixed list. An aerator is only suggested for low oxygen.
- Explanations with numbers that are not in the facts, or with amounts, chemicals or medicine, are
  thrown away.

To use it, create an API key at https://platform.claude.com, put it in `.env` as
`ANTHROPIC_API_KEY`, and run `docker compose up --detach explain`. It is billed separately from a
Claude subscription, and at most 50 requests are made per day. Without a key you see example text.

To see the ten test incidents with known causes:

```
docker compose exec explain python -m evals.run
```

Add `--pay` to ask Claude and get a score. **No score has been measured yet.**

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
