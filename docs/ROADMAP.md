# Roadmap

## Milestones
- [x] **1. Foundation:** database, readings API, simulator, basic dashboard, CI
- [ ] **2. Real data and charts:** replay a real dataset with `source="replay"`; history charts
- [ ] **3. Alerts and Telegram:** rules per species with cited thresholds; one message per
      incident, then only if it worsens or recovers; Acknowledge / Snooze / Show 24h buttons;
      link Telegram with a one-time code and ignore unlinked users
- [ ] **4. Claude explanations:** likely cause and suggested action for each alert; mock mode
      without an API key; the basic alert still goes out if Claude fails
- [ ] **5. Simulated devices:** one aerator and one feeder that affect the simulated pond;
      Telegram approval, limits and an action log
- [ ] **6. Photo check:** send a fish photo to the bot, choose the pond, get possible
      conditions, visible signs and confidence; saved to the pond's history
- [ ] **7. Chat:** dashboard and Telegram, using read-only tools (`get_readings`, `get_alerts`,
      `compare_ponds`)
- [ ] **8. Evaluation:** publish the results in the README, mistakes included
  - Photo check: accuracy on labelled images
  - Explanations: did Claude find the cause of each injected incident?
  - Chat: do its numbers match the database?

Later: real hardware (ESP32, one temperature sensor, one relay) and Bahasa Indonesia.

## Decisions

| Decision | Why | Tradeoff |
|---|---|---|
| Rules raise alerts, not Claude | Predictable, testable, cheap | Misses patterns no rule covers |
| Claude suggests, people approve | A wrong answer can't harm the fish | Slower than full autopilot |
| Oxygen emergencies use a fixed rule, with no approval | Waiting could kill the fish | Needs a well-sourced threshold |
| Telegram long polling, not a webhook | Works on a laptop with no public URL | One process must always run |
| Devices post to the same API as the simulator | Hardware can replace it later | HTTP first; MQTT is added later if needed |

## Open questions
- Dataset columns, sampling rates and licences: see [data/README.md](../data/README.md)
- Sources for tilapia alert thresholds and feeding rates
- Tilapia and English are defaults, not confirmed choices
