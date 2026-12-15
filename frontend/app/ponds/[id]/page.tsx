import Link from "next/link";
import { notFound } from "next/navigation";
import { getJson, SOURCES, type History, type Pond } from "../../api";
import { AutoRefresh } from "../../auto-refresh";
import { ReplayCredit } from "../../replay-credit";
import { Charts } from "./charts";

export const dynamic = "force-dynamic";

export default async function PondPage({ params, searchParams }: PageProps<"/ponds/[id]">) {
  const { id } = await params;
  const week = (await searchParams).range === "7d";
  const ponds = await getJson<Pond[]>("/ponds");
  const pond = ponds?.find((p) => String(p.id) === id);
  if (ponds && !pond) notFound();
  const history = pond && (await getJson<History>(`/ponds/${pond.id}/history?hours=${week ? 168 : 24}`));

  return (
    <main>
      <AutoRefresh seconds={60} />
      <p>
        <Link href="/">All ponds</Link>
      </p>
      {pond && history ? (
        <>
          <h1>
            {pond.name} <small>{pond.species}</small>
          </h1>
          <nav className="ranges" aria-label="Period">
            <Link href={`/ponds/${id}`} aria-current={week ? undefined : "page"}>
              24 hours
            </Link>
            <Link href={`/ponds/${id}?range=7d`} aria-current={week ? "page" : undefined}>
              7 days
            </Link>
          </nav>
          {history.series.length === 0 && <p>No readings in this period.</p>}
          {history.series.map(({ source, points }) => (
            <section key={source}>
              <p className="note">
                <strong>{SOURCES[source]}.</strong> Line: average per{" "}
                {history.slot_seconds === 3600 ? "hour" : `${history.slot_seconds / 60} minutes`}.
                Shaded: lowest to highest. Breaks in the line are gaps in the data.
              </p>
              <Charts
                points={points}
                start={history.start}
                end={history.end}
                slotSeconds={history.slot_seconds}
              />
              {source === "replay" && <ReplayCredit />}
            </section>
          ))}
        </>
      ) : (
        <p role="alert">Can&apos;t reach the backend. Retrying every minute.</p>
      )}
    </main>
  );
}
