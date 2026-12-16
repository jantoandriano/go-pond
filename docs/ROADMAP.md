# Roadmap

## Milestones
- [x] **1. Foundation:** database, readings API, simulator, basic dashboard, CI
- [x] **2. Real data and charts:** replay a real dataset with `source="replay"`; history charts
- [x] **3. Alerts and Telegram:** rules per species with cited thresholds; one message per
      incident, then only if it worsens or recovers; Acknowledge / Snooze / Show 24h buttons;
      link Telegram with a one-time code and ignore unlinked users
- [x] **4. Claude explanations:** likely cause and suggested action for each alert; mock mode
      without an API key; the basic alert still goes out if Claude fails
- [x] **5. Simulated devices:** one aerator and one feeder that affect the simulated pond;
      Telegram approval, limits and an action log
- [ ] **6. Photo check:** send a fish photo to the bot, choose the pond, get possible
      conditions, visible signs and confidence; saved to the pond's history
- [ ] **7. Chat:** dashboard and Telegram, using read-only tools (`get_readings`, `get_alerts`,
      `compare_ponds`)
- [ ] **8. Evaluation:** publish the results in the README, mistakes included
  - Photo check: accuracy on labelled images
  - Explanations: did Claude find the cause of each injected incident?
  - Chat: do its numbers match the database?

Later: real hardware (ESP32, one temperature sensor, one relay, and a current sensor that shows
whether the aerator really runs), Bahasa Indonesia, and WhatsApp.

## Decisions

| Decision | Why | Tradeoff |
|---|---|---|
| Rules raise alerts, not Claude | Predictable, testable, cheap | Misses patterns no rule covers |
| Claude suggests, people approve | A wrong answer can't harm the fish | Slower than full autopilot |
| Oxygen emergencies use a fixed rule, with no approval | Waiting could kill the fish | Needs a well-sourced threshold |
| Telegram long polling, not a webhook | Works on a laptop with no public URL | One process must always run |
| Devices post to the same API as the simulator | Hardware can replace it later | HTTP first; MQTT is added later if needed |
| Replay catfish, not tilapia | Both tilapia datasets failed our checks: see [data/README.md](../data/README.md) | Two species, so two sets of thresholds |
| Replay shifts dates but keeps clock times | Day and night patterns stay true, and the original time is stored | The ten recorded days repeat, with a jump at the restart |
| Charts use averages with lowest and highest values | A full day of readings is too many to send | Single readings are not shown |
| Rules use the median of the last 10 minutes | Short spikes and sensor noise don't raise alerts | An alert comes a few minutes later |
| Rules and the Telegram bot are separate processes | A Telegram failure can't stop the rules | Two more containers |
| Linking codes come from a command, not the dashboard | The dashboard has no login, so anyone could link themselves | Less convenient |
| Gemini as a free alternative to Claude | Anyone can try the app without paying | Two services to maintain, and Google may use free requests |
| Devices ask for work every few seconds | They need no public address, and real hardware can replace the simulator | A command takes a few seconds to arrive |
| The aerator runs its full 60 minutes, also when oxygen recovers sooner | Stopping early would switch it on and off while the cause is still there | Uses more power than needed |
| People press "Already on" after using a switch by hand | Simple, and no extra hardware | People forget. Only a current sensor would be reliable |
| A meal is handed out once, and counts as given if it is not confirmed | Overfeeding harms the pond more than one missed meal | A lost answer can mean a missed meal |
| AI uses its own knowledge for now | Faster to build | Common but wrong advice is possible, so each explanation says it is unchecked |
| AI picks steps from a fixed list, without amounts | A wrong dose or feeding rate can kill fish | Less specific advice |

## Open questions
- A library of causes and actions from checked sources, for the AI to choose from. Sources can
  contradict common advice: [SRAC 4603](https://thefishsite.com/articles/managing-ammonia-in-fish-ponds)
  says aerating or flushing a pond does little against ammonia
- Harder test incidents, checked by a fish farming expert, and the same test with Claude. See the
  [first results](../backend/evals/results/2026-12-16-gemini.md)
- Feeding rates for catfish, and a pond source for when to stop feeding tilapia: the current one is
  about tanks
- A source for how long an aerator should run. 60 minutes is our own choice
- A final, published source for catfish limits: one of the current ones is a draft standard
- A dataset with usable ammonia readings
- The photo dataset in [data/README.md](../data/README.md) has not been checked yet
