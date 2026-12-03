import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchImportedResources, ImportedResource } from "../api/zia";
import { fetchImportedZpaResources } from "../api/zpa";
import Accordion from "./Accordion";
import LoadingSpinner from "./LoadingSpinner";
import ErrorMessage from "./ErrorMessage";

// Read-only views of the import-only types
// (services/zia_extra_resources.py and services/zpa_extra_resources.py).

interface ResourceType {
  type: string;
  label: string;
  singleton?: boolean;
}

interface Family {
  title: string;
  types: ResourceType[];
}

const list = (type: string, label: string): ResourceType => ({ type, label });
const one = (type: string, label: string): ResourceType => ({ type, label, singleton: true });

export const IMPORTED_FAMILIES = {
  threat: [
    {
      title: "Advanced Threat Protection",
      types: [
        one("atp_settings", "Settings"),
        one("atp_security_exceptions", "Security Exceptions"),
        one("atp_malicious_urls", "Malicious URLs"),
      ],
    },
    {
      title: "Malware Protection",
      types: [
        one("malware_policy", "Policy"),
        one("malware_inspection", "Inspection"),
        one("malware_protocols", "Protocols"),
        one("malware_settings", "Settings"),
      ],
    },
    {
      title: "Sandbox & Mobile Threat Settings",
      types: [one("sandbox_settings", "Sandbox"), one("mobile_threat_settings", "Mobile Threats")],
    },
  ],
  webFilter: [
    {
      title: "File Type & FTP Control",
      types: [
        list("file_type_rule", "File Type Rules"),
        list("custom_file_type", "Custom File Types"),
        one("ftp_control_settings", "FTP Control"),
      ],
    },
    {
      title: "Browser Isolation & Adaptive Access",
      types: [
        list("browser_isolation_profile", "Isolation Profiles"),
        list("adaptive_access_profile", "Adaptive Access Profiles"),
        list("adaptive_access_profile_rule", "Adaptive Access Rules"),
      ],
    },
    {
      title: "HTTP Header Control",
      types: [
        list("http_header_profile", "Header Profiles"),
        list("http_header_action_profile", "Action Profiles"),
      ],
    },
  ],
  trafficFwd: [
    {
      title: "Gateways & Data Centers",
      types: [
        list("zpa_gateway", "ZPA Gateways"),
        list("dedicated_ip_gateway", "Dedicated IP Gateways"),
        list("extranet", "Extranets"),
        list("dc_exclusion", "DC Exclusions"),
        list("vzen_cluster", "Virtual ZEN Clusters"),
        list("vzen_node", "Virtual ZEN Nodes"),
      ],
    },
  ],
  networkSec: [
    {
      title: "IPv6",
      types: [
        one("ipv6_settings", "Settings"),
        list("ipv6_source_group", "Source Groups"),
        list("ipv6_destination_group", "Destination Groups"),
        list("dns64_prefix", "DNS64 Prefixes"),
        list("nat64_prefix", "NAT64 Prefixes"),
      ],
    },
    {
      title: "DNS Gateways & Time Windows",
      types: [
        list("dns_gateway", "DNS Gateways"),
        list("dns_application_group", "DNS Application Groups"),
        list("time_window", "Time Windows"),
      ],
    },
  ],
  identity: [
    {
      title: "Authentication Settings",
      types: [
        one("authentication_settings", "Authentication"),
        one("auth_exempted_urls", "Exempted URLs"),
        one("password_expiry_settings", "Password Expiry"),
      ],
    },
  ],
  dlp: [
    {
      title: "SaaS & Email Rules",
      types: [
        list("casb_dlp_rule", "CASB DLP Rules"),
        list("casb_malware_rule", "CASB Malware Rules"),
        list("email_dlp_rule", "Email DLP Rules"),
      ],
    },
    {
      title: "Endpoint DLP",
      types: [
        list("endpoint_dlp_rule", "Rules"),
        list("endpoint_dlp_resource", "Resources"),
        list("endpoint_dlp_resource_group", "Resource Groups"),
        list("endpoint_custom_app", "Custom Apps"),
        list("endpoint_application_group", "Application Groups"),
      ],
    },
    {
      title: "DLP Resources & Options",
      types: [
        list("dlp_notification_template", "Notification Templates"),
        list("dlp_icap_server", "ICAP Servers"),
        list("dlp_incident_receiver", "Incident Receivers"),
        list("dlp_idm_profile", "IDM Profiles"),
        list("dlp_edm_schema", "EDM Schemas"),
        one("web_dlp_global_options", "Web DLP Options"),
      ],
    },
  ],
  administration: [
    {
      title: "Alerts",
      types: [
        list("alert_definition", "Definitions"),
        list("alert_rule", "Rules"),
        list("alert_ueba_rule", "UEBA Rules"),
        list("alert_webhook", "Webhooks"),
        list("alert_subscription", "Subscriptions"),
      ],
    },
    {
      title: "Log Streaming (NSS)",
      types: [
        list("nss_server", "Servers"),
        list("nss_feed", "Feeds"),
        list("nss_collector", "Collectors"),
      ],
    },
    {
      title: "End User Experience",
      types: [
        one("end_user_notification", "End User Notifications"),
        list("user_confirmation_template", "Confirmation Templates"),
        one("remote_assistance", "Remote Assistance"),
      ],
    },
    {
      title: "Certificates, Integrations & Subscriptions",
      types: [
        list("intermediate_ca_certificate", "Intermediate CA Certificates"),
        list("integration_partner", "Integration Partners"),
        list("crowdstrike_endpoint", "CrowdStrike Endpoints"),
        list("risk_profile", "Risk Profiles"),
        list("email_recipient_profile", "Email Recipient Profiles"),
        list("subscription", "Subscriptions"),
      ],
    },
  ],
} satisfies Record<string, Family[]>;

export const IMPORTED_ZPA_FAMILIES = {
  infrastructure: [
    {
      title: "Branch & Cloud Connectors",
      types: [
        list("branch_connector", "Branch Connectors"),
        list("branch_connector_group", "Branch Connector Groups"),
        list("cloud_connector", "Cloud Connectors"),
        list("cloud_connector_group", "Cloud Connector Groups"),
      ],
    },
    {
      title: "Private Cloud",
      types: [
        list("private_cloud", "Private Clouds"),
        list("private_cloud_controller", "Controllers"),
        list("private_cloud_controller_group", "Controller Groups"),
      ],
    },
    {
      title: "Provisioning Keys",
      types: [
        list("connector_provisioning_key", "App Connector Keys"),
        list("service_edge_provisioning_key", "Service Edge Keys"),
      ],
    },
    {
      title: "Schedules, Versions & Networks",
      types: [
        one("connector_schedule", "Connector Schedule"),
        one("service_edge_schedule", "Service Edge Schedule"),
        list("version_profile", "Version Profiles"),
        list("extranet_resource_partner", "Extranet Partners"),
        list("c2c_ip_range", "Client-to-Client IP Ranges"),
      ],
    },
  ],
  policy: [
    {
      title: "Other Policy Types",
      types: [
        list("policy_capabilities", "Capabilities"),
        list("policy_clientless", "Clientless"),
        list("policy_credential", "Credential"),
        list("policy_portal", "Portal"),
        list("policy_vpn", "VPN"),
        list("policy_redirection", "Redirection"),
        list("policy_siem", "SIEM"),
      ],
    },
    {
      title: "Tags, Group Sets & Step-Up Auth",
      types: [
        list("tag_namespace", "Tag Namespaces"),
        list("tag_group", "Tag Groups"),
        list("policy_group_set", "Policy Group Sets"),
        list("step_up_auth_level", "Step-Up Auth Levels"),
      ],
    },
  ],
  security: [
    {
      title: "AppProtection",
      types: [
        list("inspection_profile", "Profiles"),
        list("inspection_custom_control", "Custom Controls"),
        list("inspection_predefined_control", "Predefined Controls"),
        list("browser_protection_profile", "Browser Protection"),
      ],
    },
    {
      title: "Browser Isolation",
      types: [
        list("isolation_profile", "Isolation Profiles"),
        list("cbi_profile", "CBI Profiles"),
        list("cbi_zpa_profile", "CBI ZPA Profiles"),
        list("cbi_banner", "Banners"),
        list("cbi_certificate", "Certificates"),
        list("managed_browser_profile", "Managed Browsers"),
      ],
    },
  ],
  userPortals: [
    {
      title: "Portal Links & AUP",
      types: [list("user_portal_link", "Links"), list("user_portal_aup", "Acceptable Use Policies")],
    },
  ],
  pra: [
    {
      title: "Approvals & Credential Pools",
      types: [list("pra_approval", "Approvals"), list("pra_credential_pool", "Credential Pools")],
    },
  ],
  administration: [
    {
      title: "Administrators & API Access",
      types: [
        list("administrator", "Administrators"),
        list("admin_role", "Roles"),
        list("permission_group", "Permission Groups"),
        list("api_key", "API Keys"),
        list("emergency_access_user", "Emergency Access Users"),
      ],
    },
    {
      title: "Authentication",
      types: [
        one("auth_domains", "Domains"),
        one("sso_login_options", "SSO Login Options"),
        one("iam_idp_mapping", "IdP Mapping"),
        one("session_reauth_settings", "Session Reauthentication"),
      ],
    },
    {
      title: "Tenant Settings",
      types: [
        list("client_setting", "Client Settings"),
        one("zia_cloud_config", "ZIA Cloud"),
        list("config_override", "Config Overrides"),
        list("business_continuity_settings", "Business Continuity"),
        list("tenant_federation", "Federation"),
        list("tenant_federation_partner", "Federation Partners"),
      ],
    },
  ],
} satisfies Record<string, Family[]>;

const SOURCES = {
  zia: fetchImportedResources,
  zpa: fetchImportedZpaResources,
};

type Product = keyof typeof SOURCES;

function fieldLabel(key: string): string {
  const spaced = key.replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/_/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "-";
  if (Array.isArray(value)) {
    if (value.length === 0) return "-";
    return value
      .map((v) => {
        const name = v && typeof v === "object" ? (v as { name?: unknown }).name : undefined;
        return name ? String(name) : formatValue(v);
      })
      .join("\n");
  }
  if (typeof value === "object") return JSON.stringify(value, null, 2);
  return String(value);
}

function FieldTable({ config, hide }: { config: Record<string, unknown>; hide: string[] }) {
  const fields = Object.entries(config).filter(([k]) => !hide.includes(k));
  if (fields.length === 0) return <p className="text-xs text-gray-400">No settings returned.</p>;
  return (
    <div className="max-h-96 overflow-auto">
      <table className="min-w-full text-xs">
        <tbody className="divide-y divide-gray-100">
          {fields.map(([key, value]) => (
            <tr key={key}>
              <td className="py-1 pr-4 align-top text-gray-500 whitespace-nowrap">{fieldLabel(key)}</td>
              <td className="py-1 text-gray-800 whitespace-pre-wrap break-all">{formatValue(value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ResourceList({ items }: { items: ImportedResource[] }) {
  const [filter, setFilter] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const needle = filter.toLowerCase();
  const shown = items.filter((i) => `${i.name ?? ""} ${i.id}`.toLowerCase().includes(needle));
  return (
    <div className="space-y-2">
      {items.length > 10 && (
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter by name or ID"
          className="w-full max-w-xs border border-gray-300 rounded-md px-3 py-1.5 text-sm"
        />
      )}
      <p className="text-xs text-gray-400">{shown.length} of {items.length}</p>
      <ul className="divide-y divide-gray-100 border border-gray-200 rounded-md bg-white">
        {shown.map((item) => (
          <li key={item.id}>
            <button
              onClick={() => setExpanded(expanded === item.id ? null : item.id)}
              aria-expanded={expanded === item.id}
              className="w-full flex justify-between gap-4 px-3 py-2 text-left text-sm hover:bg-gray-50"
            >
              <span className="text-gray-900">{item.name || item.id}</span>
              <span className="font-mono text-xs text-gray-400">{item.id}</span>
            </button>
            {expanded === item.id && (
              <div className="px-3 pb-3">
                <FieldTable config={item.config} hide={[]} />
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function FamilyView({
  tenantName,
  family,
  product,
}: {
  tenantName: string;
  family: Family;
  product: Product;
}) {
  const [active, setActive] = useState(family.types[0]);
  const { data, isLoading, error } = useQuery({
    queryKey: [`${product}-imported`, tenantName, active.type],
    queryFn: () => SOURCES[product](tenantName, active.type),
  });

  function body() {
    if (isLoading) return <LoadingSpinner />;
    if (error) return <ErrorMessage message={error instanceof Error ? error.message : "Failed to load"} />;
    if (!data) return null;
    if (data.items.length === 0) {
      const message =
        data.status === "unavailable"
          ? "Not available for this tenant (not subscribed or not configured)."
          : data.status === "failed"
          ? "The last import could not read this resource."
          : "Nothing imported. Run an import if you expect data here.";
      return <p className="text-sm text-gray-400">{message}</p>;
    }
    return (
      <>
        {data.status === "failed" && (
          <p className="mb-2 text-xs text-amber-700">
            The last import could not read this resource; showing earlier data.
          </p>
        )}
        {active.singleton ? (
          <FieldTable config={data.items[0].config} hide={["id", "name"]} />
        ) : (
          <ResourceList key={active.type} items={data.items} />
        )}
      </>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-x-4 border-b border-gray-200">
        {family.types.map((t) => (
          <button
            key={t.type}
            onClick={() => setActive(t)}
            className={`-mb-px border-b-2 pb-1.5 text-sm ${
              active.type === t.type
                ? "border-zs-500 text-zs-600 font-medium"
                : "border-transparent text-gray-500 hover:text-gray-800"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {body()}
    </div>
  );
}

export default function ImportedAccordions({
  tenantName,
  families,
  product = "zia",
}: {
  tenantName: string;
  families: Family[];
  product?: Product;
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  return (
    <>
      {families.map((family) => (
        <Accordion
          key={family.title}
          title={family.title}
          isOpen={!!open[family.title]}
          onToggle={() => setOpen((prev) => ({ ...prev, [family.title]: !prev[family.title] }))}
        >
          <FamilyView tenantName={tenantName} family={family} product={product} />
        </Accordion>
      ))}
    </>
  );
}
