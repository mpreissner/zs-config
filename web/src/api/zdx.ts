import { apiFetch } from "./client";

export interface ZdxFilters {
  hours: number;
  departmentId?: number;
  locationId?: number;
}

export interface ZdxNamed {
  id: number;
  name?: string;
}

export interface ZdxDevice extends ZdxNamed {
  userid?: number;
  user_name?: string | null;
}

export interface ZdxUser extends ZdxNamed {
  email?: string;
  score?: number;
  devices?: ZdxNamed[];
}

export interface ZdxPage<T> {
  items: T[];
  truncated: boolean;
  warnings?: string[];
}

export interface ZdxDatapoint {
  timestamp: number;
  value: number;
}

export interface ZdxSeries {
  metric?: string;
  unit?: string;
  datapoints?: ZdxDatapoint[];
}

export interface ZdxHealthCategory {
  category?: string;
  instances?: { name?: string; metrics?: ZdxSeries[] }[];
}

export interface ZdxEvent {
  timestamp?: number;
  events?: { category?: string; name?: string; display_name?: string; prev?: string; curr?: string }[];
}

export interface ZdxDeviceDetail {
  hardware?: Record<string, unknown>;
  network?: Record<string, unknown>[];
  software?: Record<string, unknown>;
}

export interface ZdxProbe {
  id: number;
  name?: string;
  num_probes?: number;
  avg_score?: number;
  avg_pft?: number;
  avg_latencies?: unknown;
}

export interface ZdxDeviceApp {
  score: ZdxSeries[] | null;
  web_probes: ZdxProbe[] | null;
  cloudpath_probes: ZdxProbe[] | null;
  errors: Record<string, string>;
}

export interface ZdxHop {
  ip?: string;
  gw_mac_vendor?: string;
  pkt_sent?: number;
  pkt_rcvd?: number;
  latency_min?: number;
  latency_avg?: number;
  latency_max?: number;
}

export interface ZdxCloudPath {
  timestamp?: number;
  cloudpath?: {
    src?: string;
    dst?: string;
    num_hops?: number;
    latency?: number;
    loss?: number;
    tunnel_type?: number | string;
    hops?: ZdxHop[];
  }[];
}

export interface ZdxApp extends ZdxNamed {
  score?: number;
  total_users?: number;
  most_impacted_region?: { id?: string; country?: string };
}

export interface ZdxAppDetail {
  app:
    | (ZdxApp & {
        stats?: {
          active_users?: number;
          active_devices?: number;
          num_poor?: number;
          num_okay?: number;
          num_good?: number;
        };
      })
    | null;
  score: ZdxSeries[] | null;
  metrics: ZdxSeries[] | null;
  errors: Record<string, string>;
}

export interface ZdxAlert {
  id: number | string;
  rule_name?: string;
  severity?: string;
  alert_type?: string;
  alert_status?: string;
  started_on?: number;
  ended_on?: number;
  application?: { id?: number; name?: string };
  geolocations?: unknown[];
  departments?: unknown[];
  locations?: unknown[];
}

export interface ZdxAlertDevice extends ZdxNamed {
  userid?: number;
  userName?: string;
  userEmail?: string;
}

export interface ZdxSoftware {
  software_key: string;
  software_name?: string;
  vendor?: string;
  software_group?: string;
  sw_install_type?: string;
  user_total?: number;
  device_total?: number;
}

export interface ZdxSoftwareInstall {
  software_name?: string;
  software_version?: string;
  os?: string;
  user_id?: number;
  device_id?: number;
  hostname?: string;
  username?: string;
  install_date?: string;
}

export interface ZdxTrace {
  trace_id: number | string;
  status?: string;
  created_at?: number;
  started_at?: number;
  ended_at?: number;
  expected_time_minutes?: number;
  trace_details?: { session_name?: string; session_length_minutes?: number };
}

export interface ZdxTraceResult {
  trace: ZdxTrace | null;
  web_probes: unknown;
  cloudpath: unknown;
  health: unknown;
  events: unknown;
  top_processes: unknown;
  errors: Record<string, string>;
}

export interface ZdxTraceStart {
  session_name: string;
  session_length_minutes: number;
  probe_device: boolean;
  app_id?: number;
  web_probe_id?: number;
  cloudpath_probe_id?: number;
}

const base = (tenant: string) => `/api/v1/zdx/${encodeURIComponent(tenant)}`;
const seg = (v: string | number) => encodeURIComponent(String(v));

function qs(params: Record<string, string | number | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== "") q.set(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

const scope = (f: ZdxFilters) => ({ department_id: f.departmentId, location_id: f.locationId });
const windowed = (f: ZdxFilters) => ({ hours: f.hours, ...scope(f) });

const get = <T>(tenant: string, path: string) => apiFetch<T>(`${base(tenant)}${path}`);

export const getDepartments = (t: string) => get<ZdxNamed[]>(t, "/departments");
export const getLocations = (t: string) => get<ZdxNamed[]>(t, "/locations");

export const searchDevices = (t: string, query: string, f: ZdxFilters) =>
  get<ZdxPage<ZdxDevice>>(t, `/devices${qs({ query, ...windowed(f) })}`);
export const getDevice = (t: string, id: number, hours: number) =>
  get<ZdxDeviceDetail>(t, `/devices/${seg(id)}${qs({ hours })}`);
export const getDeviceHealth = (t: string, id: number, hours: number) =>
  get<ZdxHealthCategory[]>(t, `/devices/${seg(id)}/health${qs({ hours })}`);
export const getDeviceEvents = (t: string, id: number, hours: number) =>
  get<ZdxEvent[]>(t, `/devices/${seg(id)}/events${qs({ hours })}`);
export const getDeviceApps = (t: string, id: number, hours: number) =>
  get<ZdxApp[]>(t, `/devices/${seg(id)}/apps${qs({ hours })}`);
export const getDeviceApp = (t: string, id: number, appId: number, hours: number) =>
  get<ZdxDeviceApp>(t, `/devices/${seg(id)}/apps/${seg(appId)}${qs({ hours })}`);
export const getWebProbe = (t: string, id: number, appId: number, probeId: number, hours: number) =>
  get<ZdxSeries[]>(t, `/devices/${seg(id)}/apps/${seg(appId)}/web-probes/${seg(probeId)}${qs({ hours })}`);
export const getCloudpathProbe = (t: string, id: number, appId: number, probeId: number, hours: number) =>
  get<{ legs: unknown; path: ZdxCloudPath[] | null; errors: Record<string, string> }>(
    t,
    `/devices/${seg(id)}/apps/${seg(appId)}/cloudpath-probes/${seg(probeId)}${qs({ hours })}`
  );

export const lookupUsers = (t: string, query: string, hours: number) =>
  get<ZdxPage<ZdxUser>>(t, `/users${qs({ query, hours })}`);
export const getUser = (t: string, id: number, hours: number) =>
  get<ZdxUser>(t, `/users/${seg(id)}${qs({ hours })}`);

export const getApps = (t: string, f: ZdxFilters) => get<ZdxApp[]>(t, `/apps${qs(windowed(f))}`);
export const getApp = (t: string, id: number, f: ZdxFilters) =>
  get<ZdxAppDetail>(t, `/apps/${seg(id)}${qs(windowed(f))}`);
export const getAppUsers = (t: string, id: number, f: ZdxFilters, bucket: string) =>
  get<ZdxPage<ZdxUser>>(t, `/apps/${seg(id)}/users${qs({ ...windowed(f), score_bucket: bucket })}`);

export const getAlerts = (t: string, state: "ongoing" | "historical", f: ZdxFilters) =>
  get<ZdxPage<ZdxAlert>>(t, `/alerts${qs({ state, ...windowed(f) })}`);
export const getAlertDevices = (t: string, id: number | string, hours: number) =>
  get<ZdxPage<ZdxAlertDevice>>(t, `/alerts/${seg(id)}/devices${qs({ hours })}`);

export const getSoftware = (t: string, f: ZdxFilters) =>
  get<ZdxPage<ZdxSoftware>>(t, `/software${qs(scope(f))}`);
export const getSoftwareInstalls = (t: string, key: string, f: ZdxFilters) =>
  get<ZdxPage<ZdxSoftwareInstall>>(t, `/software-installs${qs({ key, ...scope(f) })}`);

export const getDeepTraces = (t: string, deviceId: number) =>
  get<ZdxTrace[]>(t, `/devices/${seg(deviceId)}/deeptraces`);
export const getDeepTrace = (t: string, deviceId: number, traceId: number | string) =>
  get<ZdxTraceResult>(t, `/devices/${seg(deviceId)}/deeptraces/${seg(traceId)}`);
export const startDeepTrace = (t: string, deviceId: number, body: ZdxTraceStart) =>
  apiFetch<unknown>(`${base(t)}/devices/${seg(deviceId)}/deeptraces`, {
    method: "POST",
    body: JSON.stringify(body),
  });
export const stopDeepTrace = (t: string, deviceId: number, traceId: number | string) =>
  apiFetch<void>(`${base(t)}/devices/${seg(deviceId)}/deeptraces/${seg(traceId)}`, { method: "DELETE" });
