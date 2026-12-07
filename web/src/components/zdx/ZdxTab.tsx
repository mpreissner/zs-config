import { useState } from "react";
import {
  getAlertDevices,
  getAlerts,
  getApp,
  getApps,
  getAppUsers,
  getDepartments,
  getLocations,
  getSoftware,
  getSoftwareInstalls,
  getUser,
  lookupUsers,
  searchDevices,
  ZdxAlert,
  ZdxApp,
  ZdxFilters,
  ZdxNamed,
  ZdxSoftware,
} from "../../api/zdx";
import type { Tenant } from "../../api/tenants";
import DeviceDetail from "./DeviceDetail";
import {
  asArray,
  buttonClass,
  formatTime,
  inputClass,
  linkClass,
  Load,
  Notes,
  Rail,
  Score,
  SectionErrors,
  SeriesGrid,
  Table,
  text,
  useZdxQuery,
} from "./common";

type TabId = "devices" | "users" | "apps" | "alerts" | "software";

interface TabProps {
  tenant: string;
  filters: ZdxFilters;
  openDevice: (d: ZdxNamed) => void;
}

const WINDOWS = [
  { hours: 2, label: "Last 2 hours" },
  { hours: 4, label: "Last 4 hours" },
  { hours: 8, label: "Last 8 hours" },
  { hours: 24, label: "Last 24 hours" },
  { hours: 48, label: "Last 2 days" },
  { hours: 168, label: "Last 7 days" },
  { hours: 336, label: "Last 14 days" },
];

function Search({ placeholder, onSearch }: { placeholder: string; onSearch: (q: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <form
      className="flex gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        onSearch(value.trim());
      }}
    >
      <input className={`${inputClass} w-72`} value={value} placeholder={placeholder} onChange={(e) => setValue(e.target.value)} />
      <button type="submit" className={buttonClass}>Search</button>
    </form>
  );
}

function Devices({ tenant, filters, openDevice }: TabProps) {
  const [query, setQuery] = useState("");
  const q = useZdxQuery(["zdx", tenant, "devices", query, filters], () => searchDevices(tenant, query, filters));
  return (
    <div className="space-y-3">
      <Search placeholder="Device name, user name or email" onSearch={setQuery} />
      <Load q={q}>
        <Notes truncated={q.data?.truncated} warnings={q.data?.warnings} />
        <Table
          head={["Device", "User", "ID"]}
          rows={asArray<NonNullable<typeof q.data>["items"][number]>(q.data?.items).map((d) => ({
            key: d.id,
            cells: [
              <button className={linkClass} onClick={() => openDevice(d)}>{d.name ?? d.id}</button>,
              text(d.user_name),
              <span className="font-mono text-xs text-gray-500">{d.id}</span>,
            ],
          }))}
        />
      </Load>
    </div>
  );
}

function UserDevices({ tenant, filters, openDevice, user }: TabProps & { user: ZdxNamed }) {
  const q = useZdxQuery(["zdx", tenant, "user", user.id, filters.hours], () => getUser(tenant, user.id, filters.hours));
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold text-gray-900">Devices of {user.name ?? user.id}</h4>
      <Load q={q}>
        <Table
          head={["Device", "ID"]}
          rows={asArray<ZdxNamed>(q.data?.devices).map((d) => ({
            key: d.id,
            cells: [
              <button className={linkClass} onClick={() => openDevice(d)}>{d.name ?? d.id}</button>,
              <span className="font-mono text-xs text-gray-500">{d.id}</span>,
            ],
          }))}
        />
      </Load>
    </div>
  );
}

function Users(props: TabProps) {
  const { tenant, filters } = props;
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<ZdxNamed | null>(null);
  const q = useZdxQuery(["zdx", tenant, "users", query, filters.hours], () => lookupUsers(tenant, query, filters.hours));
  return (
    <div className="space-y-3">
      <Search placeholder="Name or email" onSearch={setQuery} />
      <p className="text-xs text-gray-500">Department and location filters do not apply to users.</p>
      <Load q={q}>
        <Notes truncated={q.data?.truncated} />
        <Table
          head={["Name", "Email"]}
          rows={asArray<NonNullable<typeof q.data>["items"][number]>(q.data?.items).map((u) => ({
            key: u.id,
            cells: [
              <button className={linkClass} onClick={() => setSelected(u)}>{u.name ?? u.id}</button>,
              text(u.email),
            ],
          }))}
        />
      </Load>
      {selected && <UserDevices key={selected.id} {...props} user={selected} />}
    </div>
  );
}

function AppDetail({ tenant, filters, openDevice, app }: TabProps & { app: ZdxApp }) {
  const [bucket, setBucket] = useState("poor");
  const [user, setUser] = useState<ZdxNamed | null>(null);
  const detail = useZdxQuery(["zdx", tenant, "app", app.id, filters], () => getApp(tenant, app.id, filters));
  const users = useZdxQuery(["zdx", tenant, "appusers", app.id, filters, bucket], () =>
    getAppUsers(tenant, app.id, filters, bucket)
  );
  const stats = detail.data?.app?.stats;
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-semibold text-gray-900">{app.name ?? app.id}</h3>
      <Load q={detail}>
        <SectionErrors errors={detail.data?.errors} />
        {stats && (
          <p className="text-sm text-gray-700">
            {text(stats.active_users)} active users · {text(stats.active_devices)} active devices · {text(stats.num_poor)} poor ·{" "}
            {text(stats.num_okay)} okay · {text(stats.num_good)} good
          </p>
        )}
        <SeriesGrid series={[...asArray(detail.data?.score), ...asArray(detail.data?.metrics)]} />
      </Load>
      <div className="flex items-center gap-2">
        <h4 className="text-sm font-semibold text-gray-900">Affected users</h4>
        <select className={inputClass} value={bucket} onChange={(e) => setBucket(e.target.value)}>
          <option value="poor">Poor score</option>
          <option value="okay">Okay score</option>
          <option value="good">Good score</option>
          <option value="">All</option>
        </select>
      </div>
      <Load q={users}>
        <Notes truncated={users.data?.truncated} />
        <Table
          head={["Name", "Email", "Score"]}
          empty="No users in this score band"
          rows={asArray<NonNullable<typeof users.data>["items"][number]>(users.data?.items).map((u) => ({
            key: u.id,
            cells: [
              <button className={linkClass} onClick={() => setUser(u)}>{u.name ?? u.id}</button>,
              text(u.email),
              <Score value={u.score} />,
            ],
          }))}
        />
      </Load>
      {user && <UserDevices key={user.id} tenant={tenant} filters={filters} openDevice={openDevice} user={user} />}
    </div>
  );
}

function Applications(props: TabProps) {
  const { tenant, filters } = props;
  const [selected, setSelected] = useState<ZdxApp | null>(null);
  const q = useZdxQuery(["zdx", tenant, "apps", filters], () => getApps(tenant, filters));
  // Worst first; applications without a score go last.
  const rank = (a: ZdxApp) => (a.score === undefined || a.score < 0 ? 101 : a.score);
  const apps = [...asArray<ZdxApp>(q.data)].sort((a, b) => rank(a) - rank(b));
  return (
    <div className="space-y-4">
      <Load q={q}>
        <Table
          head={["Application", "Score", "Users", "Most impacted region"]}
          rows={apps.map((a) => ({
            key: a.id,
            cells: [
              <button className={linkClass} onClick={() => setSelected(a)}>{a.name ?? a.id}</button>,
              <Score value={a.score} />,
              text(a.total_users),
              text(a.most_impacted_region?.country ?? a.most_impacted_region?.id),
            ],
          }))}
        />
      </Load>
      {selected && <AppDetail key={selected.id} {...props} app={selected} />}
    </div>
  );
}

function AlertDevices({ tenant, filters, openDevice, alert }: TabProps & { alert: ZdxAlert }) {
  const q = useZdxQuery(["zdx", tenant, "alertdevices", alert.id, filters.hours], () =>
    getAlertDevices(tenant, alert.id, filters.hours)
  );
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold text-gray-900">Affected devices: {alert.rule_name ?? alert.id}</h4>
      <Load q={q}>
        <Notes truncated={q.data?.truncated} />
        <Table
          head={["Device", "User", "Email"]}
          empty="No affected devices in this time window"
          rows={asArray<NonNullable<typeof q.data>["items"][number]>(q.data?.items).map((d) => ({
            key: d.id,
            cells: [
              <button className={linkClass} onClick={() => openDevice(d)}>{d.name ?? d.id}</button>,
              text(d.userName),
              text(d.userEmail),
            ],
          }))}
        />
      </Load>
    </div>
  );
}

function Alerts(props: TabProps) {
  const { tenant, filters } = props;
  const [state, setState] = useState<"ongoing" | "historical">("ongoing");
  const [selected, setSelected] = useState<ZdxAlert | null>(null);
  const q = useZdxQuery(["zdx", tenant, "alerts", state, filters], () => getAlerts(tenant, state, filters));
  return (
    <div className="space-y-3">
      <select
        className={inputClass}
        value={state}
        onChange={(e) => {
          setState(e.target.value as "ongoing" | "historical");
          setSelected(null);
        }}
      >
        <option value="ongoing">Ongoing</option>
        <option value="historical">Historical (time window applies)</option>
      </select>
      <Load q={q}>
        <Notes truncated={q.data?.truncated} />
        <Table
          head={["Rule", "Severity", "Type", "Application", "Status", "Started", "Ended"]}
          empty="No alerts"
          rows={asArray<ZdxAlert>(q.data?.items).map((a) => ({
            key: a.id,
            cells: [
              <button className={linkClass} onClick={() => setSelected(a)}>{a.rule_name ?? a.id}</button>,
              text(a.severity),
              text(a.alert_type),
              text(a.application?.name),
              text(a.alert_status),
              formatTime(a.started_on),
              formatTime(a.ended_on),
            ],
          }))}
        />
      </Load>
      {selected && <AlertDevices key={selected.id} {...props} alert={selected} />}
    </div>
  );
}

function Installs({ tenant, filters, openDevice, software }: TabProps & { software: ZdxSoftware }) {
  const q = useZdxQuery(["zdx", tenant, "installs", software.software_key, filters.departmentId, filters.locationId], () =>
    getSoftwareInstalls(tenant, software.software_key, filters)
  );
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold text-gray-900">Installations: {software.software_name ?? software.software_key}</h4>
      <Load q={q}>
        <Notes truncated={q.data?.truncated} />
        <Table
          head={["Host", "User", "Version", "OS", "Installed"]}
          empty="No installations"
          rows={asArray<NonNullable<typeof q.data>["items"][number]>(q.data?.items).map((s, i) => ({
            key: i,
            cells: [
              s.device_id ? (
                <button className={linkClass} onClick={() => openDevice({ id: s.device_id!, name: s.hostname })}>
                  {s.hostname ?? s.device_id}
                </button>
              ) : (
                text(s.hostname)
              ),
              text(s.username),
              text(s.software_version),
              text(s.os),
              text(s.install_date),
            ],
          }))}
        />
      </Load>
    </div>
  );
}

function Software(props: TabProps) {
  const { tenant, filters } = props;
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<ZdxSoftware | null>(null);
  const q = useZdxQuery(["zdx", tenant, "software", filters.departmentId, filters.locationId], () =>
    getSoftware(tenant, filters)
  );
  const needle = search.trim().toLowerCase();
  const items = asArray<ZdxSoftware>(q.data?.items).filter(
    (s) => !needle || `${s.software_name} ${s.vendor}`.toLowerCase().includes(needle)
  );
  return (
    <div className="space-y-3">
      <input className={`${inputClass} w-72`} placeholder="Filter by name or vendor" value={search} onChange={(e) => setSearch(e.target.value)} />
      <p className="text-xs text-gray-500">Inventory is current state; the time window does not apply.</p>
      {selected && <Installs key={selected.software_key} {...props} software={selected} />}
      <Load q={q}>
        <Notes truncated={q.data?.truncated} />
        <Table
          head={["Software", "Vendor", "Group", "Users", "Devices"]}
          empty="No software inventory"
          rows={items.map((s) => ({
            key: s.software_key,
            cells: [
              <button className={linkClass} onClick={() => setSelected(s)}>{s.software_name ?? s.software_key}</button>,
              text(s.vendor),
              text(s.software_group),
              text(s.user_total),
              text(s.device_total),
            ],
          }))}
        />
      </Load>
    </div>
  );
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value?: number;
  options: unknown;
  onChange: (v?: number) => void;
}) {
  return (
    <label className="block text-xs font-medium text-gray-600">
      {label}
      <select
        className={`${inputClass} block mt-1`}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value ? Number(e.target.value) : undefined)}
      >
        <option value="">All</option>
        {asArray<ZdxNamed>(options).map((o) => (
          <option key={o.id} value={o.id}>{o.name ?? o.id}</option>
        ))}
      </select>
    </label>
  );
}

export default function ZdxTab({ tenant }: { tenant: Tenant }) {
  const [tab, setTab] = useState<TabId>("devices");
  const [filters, setFilters] = useState<ZdxFilters>({ hours: 2 });
  const [device, setDevice] = useState<ZdxNamed | null>(null);
  const departments = useZdxQuery(["zdx", tenant.name, "departments"], () => getDepartments(tenant.name));
  const locations = useZdxQuery(["zdx", tenant.name, "locations"], () => getLocations(tenant.name));
  const props: TabProps = { tenant: tenant.name, filters, openDevice: setDevice };
  const filterError = departments.error ?? locations.error;

  return (
    <div className="space-y-4">
      <div className="flex items-end gap-3 flex-wrap">
        <label className="block text-xs font-medium text-gray-600">
          Time window
          <select
            className={`${inputClass} block mt-1`}
            value={filters.hours}
            onChange={(e) => setFilters({ ...filters, hours: Number(e.target.value) })}
          >
            {WINDOWS.map((w) => (
              <option key={w.hours} value={w.hours}>{w.label}</option>
            ))}
          </select>
        </label>
        <FilterSelect label="Department" value={filters.departmentId} options={departments.data} onChange={(departmentId) => setFilters({ ...filters, departmentId })} />
        <FilterSelect label="Location" value={filters.locationId} options={locations.data} onChange={(locationId) => setFilters({ ...filters, locationId })} />
      </div>
      {filterError && (
        <p className="text-xs text-amber-700">
          Filter lists unavailable: {filterError instanceof Error ? filterError.message : "request failed"}
        </p>
      )}

      {device && (
        <DeviceDetail key={device.id} tenant={tenant.name} device={device} hours={filters.hours} onBack={() => setDevice(null)} />
      )}

      {/* Stays mounted behind a device so searches and selections survive "Back". */}
      <div className={device ? "hidden" : "space-y-4"}>
        <Rail<TabId>
          active={tab}
          onChange={setTab}
          tabs={[
            { id: "devices", label: "Devices" },
            { id: "users", label: "Users" },
            { id: "apps", label: "Applications" },
            { id: "alerts", label: "Alerts" },
            { id: "software", label: "Software" },
          ]}
        />
        {tab === "devices" && <Devices {...props} />}
        {tab === "users" && <Users {...props} />}
        {tab === "apps" && <Applications {...props} />}
        {tab === "alerts" && <Alerts {...props} />}
        {tab === "software" && <Software {...props} />}
      </div>
    </div>
  );
}
