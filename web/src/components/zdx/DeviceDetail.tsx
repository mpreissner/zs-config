import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import ConfirmDialog from "../ConfirmDialog";
import ErrorMessage from "../ErrorMessage";
import {
  getCloudpathProbe,
  getDeepTrace,
  getDeepTraces,
  getDevice,
  getDeviceApp,
  getDeviceApps,
  getDeviceEvents,
  getDeviceHealth,
  getWebProbe,
  startDeepTrace,
  stopDeepTrace,
  ZdxNamed,
  ZdxProbe,
  ZdxTrace,
  ZdxTraceStart,
} from "../../api/zdx";
import {
  asArray,
  buttonClass,
  CloudPathView,
  EventsView,
  formatTime,
  HealthView,
  inputClass,
  linkClass,
  Load,
  Rail,
  Score,
  SectionErrors,
  SeriesGrid,
  Table,
  text,
  useZdxQuery,
} from "./common";

interface Props {
  tenant: string;
  device: ZdxNamed;
  hours: number;
}

type Section = "overview" | "health" | "events" | "apps" | "traces";

function Facts({ title, data }: { title: string; data?: Record<string, unknown> }) {
  const entries = Object.entries(data ?? {}).filter(([, v]) => v !== null && v !== "");
  if (entries.length === 0) return null;
  return (
    <div className="border border-gray-200 rounded-md p-3">
      <h4 className="text-sm font-semibold text-gray-900 mb-2">{title}</h4>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
        {entries.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-gray-500">{k.replace(/_/g, " ")}</dt>
            <dd className="text-gray-900 break-all">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function Overview({ tenant, device, hours }: Props) {
  const q = useZdxQuery(["zdx", tenant, "device", device.id, hours], () => getDevice(tenant, device.id, hours));
  return (
    <Load q={q}>
      <div className="grid gap-3 lg:grid-cols-2">
        <Facts title="Hardware" data={q.data?.hardware} />
        <Facts title="Software" data={q.data?.software} />
        {asArray<Record<string, unknown>>(q.data?.network).map((n, i) => (
          <Facts key={i} title={`Network adapter ${i + 1}`} data={n} />
        ))}
      </div>
      {q.data && !q.data.hardware && !q.data.software && !q.data.network && (
        <p className="text-sm text-gray-400">No details reported for this time window</p>
      )}
    </Load>
  );
}

function Health({ tenant, device, hours }: Props) {
  const q = useZdxQuery(["zdx", tenant, "health", device.id, hours], () => getDeviceHealth(tenant, device.id, hours));
  return (
    <Load q={q}>
      <HealthView health={q.data} />
    </Load>
  );
}

function Events({ tenant, device, hours }: Props) {
  const q = useZdxQuery(["zdx", tenant, "events", device.id, hours], () => getDeviceEvents(tenant, device.id, hours));
  return (
    <Load q={q}>
      <EventsView events={q.data} />
    </Load>
  );
}

function WebProbe({ tenant, device, hours, appId, probe }: Props & { appId: number; probe: ZdxProbe }) {
  const q = useZdxQuery(["zdx", tenant, "webprobe", device.id, appId, probe.id, hours], () =>
    getWebProbe(tenant, device.id, appId, probe.id, hours)
  );
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold text-gray-900">Web probe: {probe.name ?? probe.id}</h4>
      <Load q={q}>
        <SeriesGrid series={q.data} />
      </Load>
    </div>
  );
}

function CloudProbe({ tenant, device, hours, appId, probe }: Props & { appId: number; probe: ZdxProbe }) {
  const q = useZdxQuery(["zdx", tenant, "cloudprobe", device.id, appId, probe.id, hours], () =>
    getCloudpathProbe(tenant, device.id, appId, probe.id, hours)
  );
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold text-gray-900">Cloud path: {probe.name ?? probe.id}</h4>
      <Load q={q}>
        <SectionErrors errors={q.data?.errors} />
        <CloudPathView path={q.data?.path} />
      </Load>
    </div>
  );
}

function AppProbes({ tenant, device, hours, appId }: Props & { appId: number }) {
  const [web, setWeb] = useState<ZdxProbe | null>(null);
  const [cloud, setCloud] = useState<ZdxProbe | null>(null);
  const q = useZdxQuery(["zdx", tenant, "deviceapp", device.id, appId, hours], () =>
    getDeviceApp(tenant, device.id, appId, hours)
  );
  const props = { tenant, device, hours, appId };
  return (
    <Load q={q}>
      <div className="space-y-4">
        <SectionErrors errors={q.data?.errors} />
        <SeriesGrid series={q.data?.score} />
        <Table
          head={["Web probe", "Runs", "Avg score", "Avg page fetch (ms)"]}
          empty="No web probes"
          rows={asArray<ZdxProbe>(q.data?.web_probes).map((p) => ({
            key: p.id,
            cells: [
              <button className={linkClass} onClick={() => setWeb(p)}>{p.name ?? p.id}</button>,
              text(p.num_probes),
              <Score value={p.avg_score} />,
              text(p.avg_pft),
            ],
          }))}
        />
        {web && <WebProbe key={web.id} {...props} probe={web} />}
        <Table
          head={["Cloud path probe", "Runs"]}
          empty="No cloud path probes"
          rows={asArray<ZdxProbe>(q.data?.cloudpath_probes).map((p) => ({
            key: p.id,
            cells: [
              <button className={linkClass} onClick={() => setCloud(p)}>{p.name ?? p.id}</button>,
              text(p.num_probes),
            ],
          }))}
        />
        {cloud && <CloudProbe key={cloud.id} {...props} probe={cloud} />}
      </div>
    </Load>
  );
}

function Apps({ tenant, device, hours }: Props) {
  const [selected, setSelected] = useState<ZdxNamed | null>(null);
  const q = useZdxQuery(["zdx", tenant, "deviceapps", device.id, hours], () => getDeviceApps(tenant, device.id, hours));
  return (
    <Load q={q}>
      <div className="space-y-4">
        <Table
          head={["Application", "Score"]}
          rows={asArray<ZdxNamed & { score?: number }>(q.data).map((a) => ({
            key: a.id,
            cells: [
              <button className={linkClass} onClick={() => setSelected(a)}>{a.name ?? a.id}</button>,
              <Score value={a.score} />,
            ],
          }))}
        />
        {selected && (
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-gray-900">{selected.name ?? selected.id}</h3>
            <AppProbes key={selected.id} tenant={tenant} device={device} hours={hours} appId={selected.id} />
          </div>
        )}
      </div>
    </Load>
  );
}

const finished = (status?: string) => /complet|stop|fail|abort|expired|cancel|delet/i.test(status ?? "");

function StartTrace({ tenant, device, hours }: Props) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [minutes, setMinutes] = useState(5);
  const [probeDevice, setProbeDevice] = useState(true);
  const [appId, setAppId] = useState("");
  const [webId, setWebId] = useState("");
  const [cloudId, setCloudId] = useState("");
  const [confirming, setConfirming] = useState(false);

  const apps = useZdxQuery(["zdx", tenant, "deviceapps", device.id, hours], () => getDeviceApps(tenant, device.id, hours));
  const probes = useZdxQuery(
    ["zdx", tenant, "deviceapp", device.id, Number(appId), hours],
    () => getDeviceApp(tenant, device.id, Number(appId), hours),
    appId !== ""
  );

  const start = useMutation({
    mutationFn: (body: ZdxTraceStart) => startDeepTrace(tenant, device.id, body),
    onSuccess: () => {
      setName("");
      client.invalidateQueries({ queryKey: ["zdx", tenant, "traces", device.id] });
    },
  });

  const probeSelect = (label: string, value: string, set: (v: string) => void, list: unknown) => (
    <label className="block text-xs font-medium text-gray-600">
      {label}
      <select className={`${inputClass} block mt-1`} value={value} onChange={(e) => set(e.target.value)} disabled={!appId}>
        <option value="">Default</option>
        {asArray<ZdxProbe>(list).map((p) => (
          <option key={p.id} value={p.id}>{p.name ?? p.id}</option>
        ))}
      </select>
    </label>
  );

  return (
    <div className="space-y-2 border border-gray-200 rounded-md p-3">
      <h4 className="text-sm font-semibold text-gray-900">New deep trace</h4>
      <form
        className="flex items-end gap-3 flex-wrap"
        onSubmit={(e) => {
          e.preventDefault();
          setConfirming(true);
        }}
      >
        <label className="block text-xs font-medium text-gray-600">
          Session name
          <input className={`${inputClass} block mt-1`} value={name} maxLength={64} required onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="block text-xs font-medium text-gray-600">
          Length
          <select className={`${inputClass} block mt-1`} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
            {[5, 15, 30, 60].map((m) => (
              <option key={m} value={m}>{m} min</option>
            ))}
          </select>
        </label>
        <label className="block text-xs font-medium text-gray-600">
          Application
          <select
            className={`${inputClass} block mt-1`}
            value={appId}
            onChange={(e) => {
              setAppId(e.target.value);
              setWebId("");
              setCloudId("");
            }}
          >
            <option value="">None</option>
            {asArray<ZdxNamed>(apps.data).map((a) => (
              <option key={a.id} value={a.id}>{a.name ?? a.id}</option>
            ))}
          </select>
        </label>
        {probeSelect("Web probe", webId, setWebId, probes.data?.web_probes)}
        {probeSelect("Cloud path probe", cloudId, setCloudId, probes.data?.cloudpath_probes)}
        <label className="flex items-center gap-2 text-xs text-gray-600 pb-2">
          <input type="checkbox" checked={probeDevice} onChange={(e) => setProbeDevice(e.target.checked)} />
          Collect device stats
        </label>
        <button type="submit" className={buttonClass} disabled={!name.trim() || start.isPending}>
          {start.isPending ? "Starting..." : "Start trace"}
        </button>
      </form>
      {start.error && <ErrorMessage message={start.error instanceof Error ? start.error.message : "Start failed"} />}
      {confirming && (
        <ConfirmDialog
          title="Start deep trace?"
          message={`This runs a ${minutes}-minute diagnostic session on ${device.name ?? device.id}.`}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            start.mutate({
              session_name: name.trim(),
              session_length_minutes: minutes,
              probe_device: probeDevice,
              app_id: appId ? Number(appId) : undefined,
              web_probe_id: webId ? Number(webId) : undefined,
              cloudpath_probe_id: cloudId ? Number(cloudId) : undefined,
            });
          }}
        />
      )}
    </div>
  );
}

/** Result shapes are not verified against live data, so unknown ones are shown as JSON. */
function Raw({ value }: { value: unknown }) {
  if (!value || (typeof value === "object" && Object.keys(value as object).length === 0)) {
    return <p className="text-sm text-gray-400">No data</p>;
  }
  return <pre className="text-xs bg-gray-50 rounded-md p-3 overflow-auto max-h-80">{JSON.stringify(value, null, 2)}</pre>;
}

function TraceResult({ tenant, device, traceId }: { tenant: string; device: ZdxNamed; traceId: number | string }) {
  const q = useZdxQuery(["zdx", tenant, "trace", device.id, traceId], () => getDeepTrace(tenant, device.id, traceId));
  const r = q.data;
  const known = (v: unknown, key: string) => asArray<Record<string, unknown>>(v).some((x) => key in x);
  return (
    <Load q={q}>
      {r && (
        <div className="space-y-4">
          <div className="flex items-center gap-3">
            <p className="text-sm text-gray-700">Status: {text(r.trace?.status)}</p>
            <button className={linkClass} onClick={() => q.refetch()}>Refresh</button>
          </div>
          <SectionErrors errors={r.errors} />
          <h4 className="text-sm font-semibold text-gray-900">Web probe metrics</h4>
          {known(r.web_probes, "datapoints") ? <SeriesGrid series={r.web_probes} /> : <Raw value={r.web_probes} />}
          <h4 className="text-sm font-semibold text-gray-900">Cloud path</h4>
          {known(r.cloudpath, "cloudpath") ? <CloudPathView path={r.cloudpath} /> : <Raw value={r.cloudpath} />}
          <h4 className="text-sm font-semibold text-gray-900">Device health</h4>
          {known(r.health, "instances") ? <HealthView health={r.health} /> : <Raw value={r.health} />}
          <h4 className="text-sm font-semibold text-gray-900">Events</h4>
          {known(r.events, "events") ? <EventsView events={r.events} /> : <Raw value={r.events} />}
          <h4 className="text-sm font-semibold text-gray-900">Top processes</h4>
          <Raw value={r.top_processes} />
        </div>
      )}
    </Load>
  );
}

function Traces(props: Props) {
  const { tenant, device } = props;
  const client = useQueryClient();
  const [selected, setSelected] = useState<number | string | null>(null);
  const [stopping, setStopping] = useState<ZdxTrace | null>(null);
  const q = useZdxQuery(["zdx", tenant, "traces", device.id], () => getDeepTraces(tenant, device.id));
  const stop = useMutation({
    mutationFn: (traceId: number | string) => stopDeepTrace(tenant, device.id, traceId),
    onSuccess: (_, traceId) => {
      client.invalidateQueries({ queryKey: ["zdx", tenant, "traces", device.id] });
      client.invalidateQueries({ queryKey: ["zdx", tenant, "trace", device.id, traceId] });
    },
  });

  return (
    <div className="space-y-4">
      <StartTrace {...props} />
      <button className={linkClass} onClick={() => q.refetch()}>Refresh list</button>
      {stop.error && <ErrorMessage message={stop.error instanceof Error ? stop.error.message : "Stop failed"} />}
      <Load q={q}>
        <Table
          head={["Session", "Status", "Created", "Length", ""]}
          empty="No deep traces for this device"
          rows={asArray<ZdxTrace>(q.data).map((t) => ({
            key: t.trace_id,
            cells: [
              <button className={linkClass} onClick={() => setSelected(t.trace_id)}>
                {t.trace_details?.session_name ?? t.trace_id}
              </button>,
              text(t.status),
              formatTime(t.created_at),
              t.trace_details?.session_length_minutes ? `${t.trace_details.session_length_minutes} min` : "-",
              finished(t.status) ? null : (
                <button className={buttonClass} disabled={stop.isPending} onClick={() => setStopping(t)}>Stop</button>
              ),
            ],
          }))}
        />
      </Load>
      {selected !== null && <TraceResult key={selected} tenant={tenant} device={device} traceId={selected} />}
      {stopping && (
        <ConfirmDialog
          destructive
          title="Stop deep trace?"
          message={`Stop "${stopping.trace_details?.session_name ?? stopping.trace_id}" on ${device.name ?? device.id}?`}
          onCancel={() => setStopping(null)}
          onConfirm={() => {
            stop.mutate(stopping.trace_id);
            setStopping(null);
          }}
        />
      )}
    </div>
  );
}

export default function DeviceDetail(props: Props & { onBack: () => void }) {
  const [section, setSection] = useState<Section>("overview");
  return (
    <div className="space-y-4">
      <button className={`${linkClass} text-sm`} onClick={props.onBack}>← Back</button>
      <h3 className="text-base font-semibold text-gray-900">{props.device.name ?? `Device ${props.device.id}`}</h3>
      <Rail<Section>
        active={section}
        onChange={setSection}
        tabs={[
          { id: "overview", label: "Overview" },
          { id: "health", label: "Health" },
          { id: "events", label: "Events" },
          { id: "apps", label: "Applications" },
          { id: "traces", label: "Deep traces" },
        ]}
      />
      {section === "overview" && <Overview {...props} />}
      {section === "health" && <Health {...props} />}
      {section === "events" && <Events {...props} />}
      {section === "apps" && <Apps {...props} />}
      {section === "traces" && <Traces {...props} />}
    </div>
  );
}
