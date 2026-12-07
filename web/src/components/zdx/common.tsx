import type { ReactNode } from "react";
import { useQuery, QueryKey } from "@tanstack/react-query";
import LoadingSpinner from "../LoadingSpinner";
import ErrorMessage from "../ErrorMessage";
import type { ZdxCloudPath, ZdxEvent, ZdxHealthCategory, ZdxSeries } from "../../api/zdx";

export const inputClass =
  "border border-gray-300 rounded-md px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-zs-500";
export const buttonClass =
  "px-3 py-1.5 text-xs rounded-md bg-zs-500 hover:bg-zs-600 text-white disabled:opacity-50";
export const linkClass = "text-zs-500 hover:underline text-left";

/** ZDX allows 30 requests a minute: no automatic refetching or retrying. */
export function useZdxQuery<T>(key: QueryKey, fn: () => Promise<T>, enabled = true) {
  return useQuery({
    queryKey: key,
    queryFn: fn,
    enabled,
    staleTime: 60_000,
    retry: false,
    refetchOnWindowFocus: false,
  });
}

export const asArray = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);

export const formatTime = (epoch?: number) => (epoch ? new Date(epoch * 1000).toLocaleString() : "-");

export const text = (v: unknown) => (v === undefined || v === null || v === "" ? "-" : String(v));

export function Load({
  q,
  children,
}: {
  q: { isLoading: boolean; error: unknown };
  children: ReactNode;
}) {
  if (q.isLoading) return <LoadingSpinner />;
  if (q.error) return <ErrorMessage message={q.error instanceof Error ? q.error.message : "Request failed"} />;
  return <>{children}</>;
}

export function SectionErrors({ errors }: { errors?: Record<string, string> }) {
  const entries = Object.entries(errors ?? {});
  if (entries.length === 0) return null;
  return (
    <ErrorMessage message={entries.map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(" · ")} />
  );
}

export function Notes({ truncated, warnings }: { truncated?: boolean; warnings?: string[] }) {
  const notes = [...(warnings ?? [])];
  if (truncated) notes.push("Showing the first pages only. Narrow the filters to see the rest.");
  return (
    <>
      {notes.map((n) => (
        <p key={n} className="text-xs text-amber-700">{n}</p>
      ))}
    </>
  );
}

export function Rail<T extends string>({
  tabs,
  active,
  onChange,
}: {
  tabs: { id: T; label: string }[];
  active: T;
  onChange: (id: T) => void;
}) {
  return (
    <nav className="flex gap-6 border-b border-gray-200">
      {tabs.map((t) => (
        <button
          key={t.id}
          onClick={() => onChange(t.id)}
          className={`pb-2 text-sm font-medium border-b-2 transition-colors ${
            active === t.id
              ? "border-zs-500 text-zs-500"
              : "border-transparent text-gray-500 hover:text-gray-700"
          }`}
        >
          {t.label}
        </button>
      ))}
    </nav>
  );
}

export function Table({
  head,
  rows,
  empty = "No data for this time window",
}: {
  head: string[];
  rows: { key: string | number; cells: ReactNode[] }[];
  empty?: string;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-gray-200 text-sm">
        <thead className="bg-gray-50">
          <tr>
            {head.map((h) => (
              <th key={h} className="px-3 py-2 text-left text-xs font-medium text-gray-500 uppercase">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100 bg-white">
          {rows.map((r) => (
            <tr key={r.key}>
              {r.cells.map((c, i) => (
                <td key={i} className="px-3 py-2 text-gray-700">{c}</td>
              ))}
            </tr>
          ))}
          {rows.length === 0 && (
            <tr>
              <td colSpan={head.length} className="px-3 py-4 text-center text-gray-400">{empty}</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

/** ZDX score bands: 0-33 poor, 34-65 okay, 66-100 good; negative means no data. */
export function Score({ value }: { value?: number }) {
  if (value === undefined || value === null || value < 0) return <span className="text-gray-400">-</span>;
  const cls =
    value <= 33 ? "bg-red-50 text-red-700" : value <= 65 ? "bg-yellow-50 text-yellow-700" : "bg-green-50 text-green-700";
  return <span className={`px-2 py-0.5 rounded text-xs font-medium ${cls}`}>{Math.round(value)}</span>;
}

function SeriesCard({ series, title }: { series: ZdxSeries; title?: string }) {
  const points = asArray<{ timestamp: number; value: number }>(series.datapoints).filter((p) => p.value >= 0);
  const values = points.map((p) => p.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const first = points[0]?.timestamp ?? 0;
  const span = (points[points.length - 1]?.timestamp ?? 0) - first || 1;
  const line = points
    .map((p) => `${((p.timestamp - first) / span) * 100},${28 - ((p.value - min) / (max - min || 1)) * 26}`)
    .join(" ");
  const fmt = (n: number) => (Number.isInteger(n) ? n : n.toFixed(1));

  return (
    <div className="border border-gray-200 rounded-md p-3">
      <p className="text-xs font-medium text-gray-500 uppercase">
        {title ?? series.metric ?? "metric"} {series.unit ? <span className="normal-case">({series.unit})</span> : null}
      </p>
      {points.length === 0 ? (
        <p className="mt-2 text-sm text-gray-400">No data</p>
      ) : (
        <>
          <p className="text-lg font-semibold text-gray-900">{fmt(values[values.length - 1])}</p>
          <svg viewBox="0 0 100 30" preserveAspectRatio="none" className="w-full h-8 text-zs-500">
            <polyline points={line} fill="none" stroke="currentColor" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
          </svg>
          <p className="text-xs text-gray-400">
            min {fmt(min)} · avg {fmt(values.reduce((a, b) => a + b, 0) / values.length)} · max {fmt(max)}
          </p>
        </>
      )}
    </div>
  );
}

export function SeriesGrid({ series }: { series: unknown }) {
  const list = asArray<ZdxSeries>(series);
  if (list.length === 0) return <p className="text-sm text-gray-400">No data for this time window</p>;
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {list.map((s, i) => (
        <SeriesCard key={`${s.metric}-${i}`} series={s} />
      ))}
    </div>
  );
}

export function HealthView({ health }: { health: unknown }) {
  const categories = asArray<ZdxHealthCategory>(health);
  if (categories.length === 0) return <p className="text-sm text-gray-400">No health data for this time window</p>;
  return (
    <div className="space-y-4">
      {categories.map((c, i) => (
        <div key={`${c.category}-${i}`} className="space-y-2">
          <h4 className="text-sm font-semibold text-gray-900 capitalize">{c.category}</h4>
          {asArray<{ name?: string; metrics?: ZdxSeries[] }>(c.instances).map((inst, j) => (
            <div key={j} className="space-y-1">
              {inst.name && <p className="text-xs text-gray-500">{inst.name}</p>}
              <SeriesGrid series={inst.metrics} />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export function EventsView({ events }: { events: unknown }) {
  const rows = asArray<ZdxEvent>(events).flatMap((group, i) =>
    asArray<NonNullable<ZdxEvent["events"]>[number]>(group.events).map((e, j) => ({
      key: `${i}-${j}`,
      cells: [formatTime(group.timestamp), text(e.category), text(e.display_name ?? e.name), text(e.prev), text(e.curr)],
    }))
  );
  return <Table head={["Time", "Category", "Event", "Before", "After"]} rows={rows} empty="No events in this time window" />;
}

/** The most recent traceroute of each reported path. */
export function CloudPathView({ path }: { path: unknown }) {
  const samples = asArray<ZdxCloudPath>(path);
  const latest = samples[samples.length - 1];
  if (!latest) return <p className="text-sm text-gray-400">No path data for this time window</p>;
  return (
    <div className="space-y-4">
      <p className="text-xs text-gray-500">Latest sample: {formatTime(latest.timestamp)}</p>
      {asArray<NonNullable<ZdxCloudPath["cloudpath"]>[number]>(latest.cloudpath).map((leg, i) => (
        <div key={i} className="space-y-1">
          <p className="text-sm font-medium text-gray-900">
            {text(leg.src)} → {text(leg.dst)}
            <span className="ml-2 text-xs font-normal text-gray-500">
              {text(leg.num_hops)} hops · latency {text(leg.latency)} ms · loss {text(leg.loss)}%
            </span>
          </p>
          <Table
            head={["Hop", "IP", "Vendor", "Sent / received", "Latency min / avg / max"]}
            rows={asArray<NonNullable<typeof leg.hops>[number]>(leg.hops).map((h, j) => ({
              key: j,
              cells: [
                j + 1,
                <span className="font-mono text-xs">{text(h.ip)}</span>,
                text(h.gw_mac_vendor),
                `${text(h.pkt_sent)} / ${text(h.pkt_rcvd)}`,
                `${text(h.latency_min)} / ${text(h.latency_avg)} / ${text(h.latency_max)}`,
              ],
            }))}
          />
        </div>
      ))}
    </div>
  );
}
