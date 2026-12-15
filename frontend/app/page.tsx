import { AutoRefresh } from "./auto-refresh";

export const dynamic = "force-dynamic";

type Reading = {
  recorded_at: string;
  source: "synthetic" | "replay" | "device";
  temperature_c: number | null;
  ph: number | null;
  dissolved_oxygen_mg_l: number | null;
  ammonia_mg_l: number | null;
  turbidity_ntu: number | null;
};

type Pond = { id: number; name: string; species: string; latest: Reading | null };

const METRICS = [
  { key: "dissolved_oxygen_mg_l", label: "Oxygen", unit: "mg/L", digits: 1 },
  { key: "temperature_c", label: "Temperature", unit: "°C", digits: 1 },
  { key: "ph", label: "pH", unit: "", digits: 1 },
  { key: "ammonia_mg_l", label: "Ammonia", unit: "mg/L", digits: 2 },
  { key: "turbidity_ntu", label: "Turbidity", unit: "NTU", digits: 0 },
] as const;

const SOURCES = { synthetic: "Simulated data", replay: "Replayed data", device: "Live sensor" };

const STALE_AFTER_SECONDS = 60;

async function getPonds(): Promise<Pond[] | null> {
  try {
    const res = await fetch(`${process.env.API_URL ?? "http://localhost:8000"}/ponds`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

function age(iso: string) {
  const seconds = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 1000));
  const text =
    seconds < 60
      ? `${seconds}s ago`
      : seconds < 3600
        ? `${Math.floor(seconds / 60)} min ago`
        : `${Math.floor(seconds / 3600)} h ago`;
  return { text, stale: seconds > STALE_AFTER_SECONDS };
}

function PondCard({ pond }: { pond: Pond }) {
  const { latest } = pond;
  const updated = latest && age(latest.recorded_at);
  return (
    <section className="card">
      <header>
        <h2>{pond.name}</h2>
        <span>{pond.species}</span>
      </header>
      {latest && updated ? (
        <>
          <dl>
            {METRICS.map(({ key, label, unit, digits }) => {
              const value = latest[key];
              return (
                <div key={key}>
                  <dt>{label}</dt>
                  <dd>
                    {value === null ? (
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
          </dl>
          <footer className={updated.stale ? "stale" : undefined}>
            {updated.stale ? "Out of date, last reading" : "Updated"} {updated.text}
            {" · "}
            {SOURCES[latest.source]}
          </footer>
        </>
      ) : (
        <p>No readings yet. Start the simulator to see data.</p>
      )}
    </section>
  );
}

export default async function Home() {
  const ponds = await getPonds();
  return (
    <main>
      <AutoRefresh seconds={5} />
      <h1>go-pond</h1>
      {ponds ? (
        <div className="grid">
          {ponds.map((pond) => (
            <PondCard key={pond.id} pond={pond} />
          ))}
        </div>
      ) : (
        <p role="alert">Can&apos;t reach the backend. Retrying every 5 seconds.</p>
      )}
    </main>
  );
}
