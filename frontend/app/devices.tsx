import type { Device, LogEntry } from "./api";
import { ago } from "./time";

const OFFLINE_AFTER_SECONDS = 60; // devices ask for work every few seconds

const NAMES = { aerator: "Aerator", feeder: "Feeder" };

const RESULTS: Record<LogEntry["status"], string> = {
  asked: "Waiting for an answer in Telegram",
  refused: "Refused",
  expired: "Not started",
  blocked: "Not allowed",
  by_hand: "Already on, by hand",
  approved: "Starting",
  running: "Running",
  done: "Done",
  failed: "Failed",
};

function status({ kind, last_seen_at, active, by_hand_at }: Device) {
  if (!last_seen_at || ago(last_seen_at).seconds > OFFLINE_AFTER_SECONDS) return "Offline";
  if (!active && by_hand_at) return `On by hand, reported ${ago(by_hand_at).text}`;
  if (!active) return kind === "aerator" ? "Off" : "Ready";
  if (active.status === "running" && active.ends_at) {
    const minutes = Math.ceil((Date.parse(active.ends_at) - Date.now()) / 60_000);
    return `On, ${Math.max(minutes, 0)} min left`;
  }
  return RESULTS[active.status];
}

/** The devices of one pond, as rows below its readings. */
export function DeviceRows({ devices }: { devices: Device[] }) {
  return devices.map((device) => (
    <div key={device.kind}>
      <dt>{NAMES[device.kind]}</dt>
      <dd>{status(device)}</dd>
    </div>
  ));
}

export function DeviceLog({ entries }: { entries: LogEntry[] }) {
  return (
    <section className="past">
      <h2>Device log</h2>
      <p className="note">
        Simulated devices. Requests are answered in Telegram. Only the emergency rule starts the
        aerator without asking.
      </p>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>When</th>
              <th>Pond</th>
              <th>Device</th>
              <th>Result</th>
              <th>Decided by</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry) => (
              <tr key={entry.id}>
                <td>{ago(entry.created_at).text}</td>
                <td>{entry.pond_name}</td>
                <td>
                  {NAMES[entry.device]}
                  {entry.grams !== null && `, ${entry.grams.toLocaleString("en-GB")} g`}
                </td>
                <td>{RESULTS[entry.status]}</td>
                <td>{entry.decided_by ?? "Nobody"}</td>
                <td className="wrap">{entry.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
