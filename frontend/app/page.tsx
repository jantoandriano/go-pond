import Link from "next/link";
import {
  getJson,
  METRICS,
  SOURCES,
  type Alert,
  type Device,
  type Explanation,
  type LogEntry,
  type Pond,
  type Reading,
  type Source,
} from "./api";
import { AutoRefresh } from "./auto-refresh";
import { DeviceLog, DeviceRows } from "./devices";
import { ReplayCredit } from "./replay-credit";
import { ago } from "./time";

export const dynamic = "force-dynamic";

// Replay sends one reading per minute, and the recording has gaps of up to 3 minutes.
const STALE_AFTER_SECONDS: Record<Source, number> = { synthetic: 60, replay: 300, device: 60 };

// The replayed dataset has no usable pH or ammonia, so a missing value is not a sensor fault.
const NOT_IN_REPLAY = ["ph", "ammonia_mg_l"];

function age({ recorded_at, source }: Reading) {
  const { seconds, text } = ago(recorded_at);
  return { text, stale: seconds > STALE_AFTER_SECONDS[source] };
}

const LEVELS = { warning: "Warning", critical: "Critical" };

function ExplanationText({ explanation }: { explanation: Explanation }) {
  const { label, summary, causes, steps, questions } = explanation;
  return (
    <details>
      <summary>Why, and what to do</summary>
      <p className="ai-label">{label}</p>
      <p>{summary}</p>
      <h3>Possible causes</h3>
      <ul>
        {causes.map(({ name, confidence, evidence }) => (
          <li key={name}>
            {name} ({confidence} confidence). {evidence.join(" ")}
          </li>
        ))}
      </ul>
      <h3>What you can do</h3>
      <ol>
        {steps.map(({ name, reason }) => (
          <li key={name}>
            <strong>{name}.</strong> {reason}
          </li>
        ))}
      </ol>
      {questions.length > 0 && (
        <>
          <h3>To find out more</h3>
          <ul>
            {questions.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>
        </>
      )}
    </details>
  );
}

function AlertLine({ alert }: { alert: Alert }) {
  return (
    <div className={alert.resolved_at ? "alert" : `alert ${alert.level}`}>
      <strong>
        {alert.resolved_at ? "Over" : LEVELS[alert.level]}: {alert.title}
      </strong>
      <p>{alert.detail}</p>
      <p>
        Started {ago(alert.opened_at).text}
        {alert.resolved_at && `, over ${ago(alert.resolved_at).text}`}
        {alert.acknowledged_by && `. Seen by ${alert.acknowledged_by}`}
      </p>
      {alert.explanation && <ExplanationText explanation={alert.explanation} />}
    </div>
  );
}

/** The dataset's own clock has no time zone, so show it exactly as recorded. */
function originalTime(iso: string) {
  return new Date(`${iso}Z`).toLocaleString("en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  });
}

type CardProps = { pond: Pond; alerts: Alert[]; devices: Device[] };

function PondCard({ pond, alerts, devices }: CardProps) {
  const { latest } = pond;
  const updated = latest && age(latest);
  return (
    <section className="card">
      <header>
        <h2>
          <Link href={`/ponds/${pond.id}`}>{pond.name}</Link>
        </h2>
        <span>{pond.species}</span>
      </header>
      {alerts.map((alert) => (
        <AlertLine key={alert.id} alert={alert} />
      ))}
      {latest && updated ? (
        <>
          <dl>
            {METRICS.map(({ key, label, unit, digits }) => {
              const value = latest[key];
              return (
                <div key={key}>
                  <dt>{label}</dt>
                  <dd>
                    {value === null && latest.source === "replay" && NOT_IN_REPLAY.includes(key) ? (
                      <small>Not measured</small>
                    ) : value === null ? (
                      <span className="missing">No signal</span>
                    ) : (
                      <>
                        {value.toFixed(digits)} <small>{unit}</small>
                      </>
                    )}
                  </dd>
                </div>
              );
            })}
            <DeviceRows devices={devices} />
          </dl>
          <footer className={updated.stale ? "stale" : undefined}>
            {updated.stale ? "Out of date, last reading" : "Updated"} {updated.text}
            {" · "}
            {SOURCES[latest.source]}
            {latest.original_recorded_at && `, originally ${originalTime(latest.original_recorded_at)}`}
          </footer>
        </>
      ) : (
        <p>No readings yet. Start the simulator or the replay to see data.</p>
      )}
    </section>
  );
}

export default async function Home() {
  const [ponds, alerts, devices, log] = await Promise.all([
    getJson<Pond[]>("/ponds"),
    getJson<Alert[]>("/alerts"),
    getJson<Device[]>("/devices"),
    getJson<LogEntry[]>("/device-actions"),
  ]);
  const over = alerts?.filter((alert) => alert.resolved_at) ?? [];
  return (
    <main>
      <AutoRefresh seconds={5} />
      <h1>go-pond</h1>
      {ponds ? (
        <>
          <div className="grid">
            {ponds.map((pond) => (
              <PondCard
                key={pond.id}
                pond={pond}
                alerts={alerts?.filter((a) => a.pond_id === pond.id && !a.resolved_at) ?? []}
                devices={devices?.filter((d) => d.pond_id === pond.id) ?? []}
              />
            ))}
          </div>
          {!alerts && <p role="alert">Can&apos;t load alerts. Retrying every 5 seconds.</p>}
          {log && log.length > 0 && <DeviceLog entries={log} />}
          {over.length > 0 && (
            <section className="past">
              <h2>Past alerts, last 7 days</h2>
              {over.map((alert) => (
                <div key={alert.id}>
                  <Link href={`/ponds/${alert.pond_id}`}>{alert.pond_name}</Link>
                  <AlertLine alert={alert} />
                </div>
              ))}
            </section>
          )}
          {ponds.some((pond) => pond.latest?.source === "replay") && <ReplayCredit />}
        </>
      ) : (
        <p role="alert">Can&apos;t reach the backend. Retrying every 5 seconds.</p>
      )}
    </main>
  );
}
