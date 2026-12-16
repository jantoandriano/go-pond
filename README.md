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
                              Next.js dashboard, alert rules, Telegram bot, AI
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

After an alert has been sent, Claude or Gemini adds possible causes and what to do next. The fixed
rules decide what is a problem, never the AI. If the AI fails, the alert is simply not explained.

**The advice comes from the AI's general knowledge, not from checked sources, and every explanation
says so.** Our code reduces the risk, but cannot tell whether the advice is right:

- The AI only gets facts from the database, plus a list of what is not known.
- Steps come from a short fixed list. An aerator is only suggested for low oxygen.
- Explanations with numbers that are not in the facts, or with amounts, chemicals or medicine, are
  thrown away.

To use it, put one key in `.env`, then run `docker compose up --detach explain`:

| Service | Key | Cost |
|---|---|---|
| [Gemini](https://aistudio.google.com) | `GEMINI_API_KEY` | Has a free tier. Google may use what free users send to improve its products, so don't use it for a real farmer's data |
| [Claude](https://platform.claude.com) | `ANTHROPIC_API_KEY` | Paid per request, separately from a Claude subscription. Not tested yet |

If both are set, Claude is used. Without a key you see example text. At most 50 alerts are explained
per day.

In ten made-up incidents with a known cause, Gemini named the right cause first every time it
answered: 8 of 10 in the first run, when the service was overloaded twice, and 10 of 10 in the
second. The incidents are easy and no expert has checked them, so read
[the results and their limits](backend/evals/results/2026-12-16-gemini.md). To run them yourself:

```
docker compose exec explain python -m evals.run --ask
```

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
