"""ZPA config import service.

Pulls the current configuration from ZPA via the API and stores each resource
as a ZPAResource row.  Unchanged resources (same config_hash) are skipped so
re-runs are fast.  A SyncLog row records the outcome of every run.

Usage:
    service = ZPAImportService(client, tenant_id=tenant.id)

    # With a progress callback (receives (resource_type, count, total_types)):
    def on_progress(resource_type, count, total):
        print(f"{resource_type}: {count}/{total}")

    service.run(progress_callback=on_progress)
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, List, Optional

from db.database import get_session
from db.models import SyncLog, TenantConfig, ZPAResource
from services import audit_service
from services.zpa_extra_resources import (
    EXTRA_BY_TYPE,
    EXTRA_RESOURCES,
    fetch_extra,
    is_unavailable,
)


@dataclass
class ResourceDef:
    """Describes one ZPA resource type to import."""

    resource_type: str  # key stored in zpa_resources.resource_type
    list_method: str  # name of ZPAClient method that returns a list
    id_field: str = "id"  # JSON field containing the ZPA resource ID
    name_field: str = "name"  # JSON field containing a human-readable name
    list_args: dict = field(default_factory=dict)  # extra kwargs for list_method


# All resource types we import.  Order doesn't matter.
RESOURCE_DEFINITIONS: List[ResourceDef] = [
    ResourceDef("application", "list_applications"),
    ResourceDef("segment_group", "list_segment_groups"),
    ResourceDef("server_group", "list_server_groups"),
    ResourceDef("app_connector_group", "list_connector_groups"),
    ResourceDef("app_connector", "list_connectors"),
    ResourceDef("pra_portal", "list_pra_portals"),
    ResourceDef("user_portal", "list_user_portals"),
    ResourceDef("pra_credential", "list_credentials"),
    ResourceDef("idp", "list_idp"),
    ResourceDef("saml_attribute", "list_saml_attributes"),
    ResourceDef("scim_group", "_scim_groups_all"),  # handled specially in _fetch
    ResourceDef("scim_attribute", "_scim_attributes_all"),  # handled specially in _fetch
    ResourceDef("microtenant", "list_microtenants"),
    ResourceDef("enrollment_cert", "list_enrollment_certificates"),
    ResourceDef("policy_access", "list_policy_rules", list_args={"policy_type": "access"}),
    ResourceDef("policy_timeout", "list_policy_rules", list_args={"policy_type": "timeout"}),
    ResourceDef(
        "policy_forwarding", "list_policy_rules", list_args={"policy_type": "client_forwarding"}
    ),
    ResourceDef("policy_inspection", "list_policy_rules", list_args={"policy_type": "inspection"}),
    ResourceDef("policy_isolation", "list_policy_rules", list_args={"policy_type": "isolation"}),
    ResourceDef("policy_capabilities", "list_policy_rules", list_args={"policy_type": "capabilities"}),
    ResourceDef("policy_clientless", "list_policy_rules", list_args={"policy_type": "clientless"}),
    ResourceDef("policy_credential", "list_policy_rules", list_args={"policy_type": "credential"}),
    ResourceDef("policy_portal", "list_policy_rules", list_args={"policy_type": "portal_policy"}),
    ResourceDef("policy_vpn", "list_policy_rules", list_args={"policy_type": "vpn_policy"}),
    ResourceDef("policy_redirection", "list_policy_rules", list_args={"policy_type": "redirection"}),
    ResourceDef("policy_siem", "list_policy_rules", list_args={"policy_type": "siem"}),
    ResourceDef("certificate", "list_certificates"),
    ResourceDef("pra_console", "list_pra_consoles"),
    ResourceDef("service_edge_group", "list_service_edge_groups"),
    ResourceDef("service_edge", "list_service_edges"),
    ResourceDef("server", "list_servers"),
    ResourceDef("posture_profile", "list_posture_profiles", id_field="posture_udid"),
    ResourceDef("machine_group", "list_machine_groups"),
    ResourceDef("trusted_network", "list_trusted_networks"),
    ResourceDef("lss_config", "list_lss_configs"),
]


_META_KEYS = frozenset(
    {
        "creation_time",
        "modified_time",
        "modified_by",
        "creationTime",
        "modifiedTime",
        "modifiedBy",
        "lastBrokerConnectTime",
        "lastBrokerConnectTimeDuration",
        "lastBrokerDisconnectTime",
        "lastBrokerDisconnectTimeDuration",
        "applicationStartTime",
        "usageCount",
        "lastLoginTime",
        "syncVersion",
        # Connector/edge connection telemetry — computed per-call, not configuration
        "last_broker_connect_time",
        "last_broker_connect_time_duration",
        "last_broker_disconnect_time",
        "last_broker_disconnect_time_duration",
        "application_start_time",
    }
)


def _strip_meta(obj):
    """Recursively remove volatile API metadata fields before hashing."""
    if isinstance(obj, dict):
        return {k: _strip_meta(v) for k, v in obj.items() if k not in _META_KEYS}
    if isinstance(obj, list):
        return [_strip_meta(i) for i in obj]
    return obj


def _hash(obj) -> str:
    """Return SHA-256 hex digest of a JSON-serialised object, metadata stripped."""
    raw = json.dumps(_strip_meta(obj), sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


class ZPAImportService:
    def __init__(self, client, tenant_id: int):
        self.client = client
        self.tenant_id = tenant_id

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(
        self,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
        resource_types: Optional[List[str]] = None,
    ) -> SyncLog:
        """Import ZPA config into the database.

        Args:
            progress_callback: Called after each resource type is fetched.
                Signature: callback(resource_type: str, done: int, total: int)
            resource_types: If given, only import these resource_type values.

        Returns:
            The completed SyncLog ORM object.
        """
        all_defs = [
            d
            for d in RESOURCE_DEFINITIONS
            if resource_types is None or d.resource_type in resource_types
        ]
        extras = [
            e
            for e in EXTRA_RESOURCES
            if resource_types is None or e.resource_type in resource_types
        ]
        total = len(all_defs) + len(extras)

        # Resource types previously auto-disabled due to 401 — skip without calling API
        disabled_types = set(self._get_disabled_resource_types())

        with get_session() as session:
            sync = SyncLog(
                tenant_id=self.tenant_id,
                product="ZPA",
                status="RUNNING",
            )
            session.add(sync)
            session.flush()
            sync_id = sync.id

        # Capture run start once so _upsert and _mark_deleted use the same
        # timestamp — rows written this run get synced_at == run_start, and
        # _mark_deleted looks for synced_at < run_start to find stale rows.
        run_start = datetime.utcnow()

        synced = updated = deleted = 0
        errors = []
        failed_types = set()
        newly_disabled = []

        for idx, defn in enumerate(all_defs, start=1):
            if defn.resource_type in disabled_types:
                if progress_callback:
                    progress_callback(defn.resource_type, idx, total)
                continue

            try:
                records = self._fetch(defn)
            except Exception as exc:
                if "401" in str(exc):
                    self._disable_resource_type(defn.resource_type)
                    disabled_types.add(defn.resource_type)
                    newly_disabled.append(defn.resource_type)
                    audit_service.log(
                        product="ZPA",
                        operation="import_config",
                        action="DISABLE",
                        status="N/A",
                        tenant_id=self.tenant_id,
                        resource_type=defn.resource_type,
                        resource_name="marked as N/A — not entitled",
                    )
                else:
                    errors.append(f"{defn.resource_type}: {exc}")
                    failed_types.add(defn.resource_type)
                if progress_callback:
                    progress_callback(defn.resource_type, idx, total)
                continue

            s, u = self._upsert(defn, records, run_start)
            synced += s
            updated += u

            if progress_callback:
                progress_callback(defn.resource_type, idx, total)

        # Import-only types.  A feature the tenant lacks is noted for this run
        # only, so it is picked up as soon as the tenant gains it.
        state = {}
        for idx, spec in enumerate(extras, start=len(all_defs) + 1):
            try:
                records = fetch_extra(self.client, spec)
            except Exception as exc:
                failed_types.add(spec.resource_type)
                if is_unavailable(exc):
                    state[spec.resource_type] = "unavailable"
                else:
                    state[spec.resource_type] = "failed"
                    errors.append(f"{spec.resource_type}: {exc}")
            else:
                s, u = self._upsert(ResourceDef(spec.resource_type, ""), records, run_start)
                synced += s
                updated += u
            if progress_callback:
                progress_callback(spec.resource_type, idx, total)
        self._record_unavailable({e.resource_type for e in extras}, state)
        unavailable = sorted(t for t, v in state.items() if v == "unavailable")

        # Mark any resource no longer returned by the API as deleted. A type
        # whose fetch failed was not seen at all, so its rows are left alone.
        deleted = self._mark_deleted(resource_types, run_start, skip_types=failed_types)

        all_skipped = sorted(disabled_types)
        attempted = total - len(unavailable) - len(
            [
                d
                for d in all_defs
                if d.resource_type in disabled_types and d.resource_type not in newly_disabled
            ]
        )
        final_status = (
            "FAILED"
            if (errors and len(errors) == attempted)
            else ("PARTIAL" if errors else "SUCCESS")
        )

        with get_session() as session:
            sync = session.get(SyncLog, sync_id)
            sync.completed_at = datetime.utcnow()
            sync.status = final_status
            sync.resources_synced = synced
            sync.resources_updated = updated
            sync.resources_deleted = deleted
            sync.error_message = "\n".join(errors) if errors else None
            details = {"skipped_na": all_skipped, "unavailable": unavailable}
            sync.details = {k: v for k, v in details.items() if v} or None

        # Write a FAILURE entry for each resource type that errored
        for error_msg in errors:
            # error format is "resource_type: exception message"
            rtype = error_msg.split(":", 1)[0].strip()
            audit_service.log(
                product="ZPA",
                operation="import_config",
                action="READ",
                status="FAILURE",
                tenant_id=self.tenant_id,
                resource_type=rtype,
                error_message=error_msg,
            )

        audit_service.log(
            product="ZPA",
            operation="import_config",
            action="READ",
            status=final_status,
            tenant_id=self.tenant_id,
            resource_type="sync_log",
            resource_id=str(sync_id),
            details={
                "resources_synced": synced,
                "resources_updated": updated,
                "resources_deleted": deleted,
                "errors": errors or None,
            },
        )

        # Return a detached copy
        with get_session() as session:
            return session.get(SyncLog, sync_id)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _get_disabled_resource_types(self) -> list:
        with get_session() as session:
            tenant = session.get(TenantConfig, self.tenant_id)
            return list(tenant.zpa_disabled_resources or []) if tenant else []

    def _disable_resource_type(self, resource_type: str) -> None:
        with get_session() as session:
            tenant = session.get(TenantConfig, self.tenant_id)
            if tenant:
                disabled = list(tenant.zpa_disabled_resources or [])
                if resource_type not in disabled:
                    disabled.append(resource_type)
                    tenant.zpa_disabled_resources = disabled

    def _record_unavailable(self, attempted: set, state: dict) -> None:
        """Replace the recorded state of the types this run attempted."""
        with get_session() as session:
            tenant = session.get(TenantConfig, self.tenant_id)
            if tenant:
                kept = {
                    k: v
                    for k, v in (tenant.zpa_unavailable_resources or {}).items()
                    if k not in attempted
                }
                tenant.zpa_unavailable_resources = {**kept, **state}

    def clear_disabled_resource_types(self) -> None:
        with get_session() as session:
            tenant = session.get(TenantConfig, self.tenant_id)
            if tenant:
                tenant.zpa_disabled_resources = []

    def _fetch(self, defn: ResourceDef) -> list:
        """Call the appropriate ZPAClient list method."""
        if defn.list_method == "_scim_groups_all":
            return self._fetch_scim_groups_all()
        if defn.list_method == "_scim_attributes_all":
            return self._fetch_scim_attributes_all()
        method = getattr(self.client, defn.list_method)
        result = method(**defn.list_args) if defn.list_args else method()
        return result or []

    @staticmethod
    def _scim_idp_ids(idps: list) -> List[str]:
        """IdP ids to query for SCIM objects.

        Skips only IdPs that report scim_enabled False.  An IdP that omits the
        flag is still queried: skipping it would drop its objects from this
        run, and the delete pass would then flag them all as deleted.
        """
        return [
            str(idp["id"]) for idp in idps if idp.get("id") and idp.get("scim_enabled") is not False
        ]

    def _fetch_scim_groups_all(self) -> list:
        """Fetch SCIM groups across all SCIM-enabled IdPs.

        A failure for any IdP fails the whole type rather than returning the
        other IdPs' groups: a partial list would get the missing IdP's groups
        marked deleted.
        """
        groups = []
        for idp_id in self._scim_idp_ids(self.client.list_idp()):
            groups.extend(self.client.list_scim_groups(idp_id) or [])
        return groups

    def _fetch_scim_attributes_all(self) -> list:
        """Fetch SCIM user attributes across all SCIM-enabled IdPs.

        Fails the whole type on any IdP's error, as _fetch_scim_groups_all does.
        """
        attrs = []
        for idp_id in self._scim_idp_ids(self.client.list_idp()):
            attrs.extend(self.client.list_scim_attributes(idp_id) or [])
        return attrs

    def _upsert(self, defn: ResourceDef, records: list, run_start: datetime):
        """Insert or update ZPAResource rows for the fetched records.

        Returns (synced_count, updated_count, pending_audit_events).
        Audit events are returned rather than written inline so the caller can
        write them AFTER the session closes — writing inside the session would
        create a nested session that blocks on the SQLite write lock.
        """
        synced = updated = 0
        pending_audit: list = []

        with get_session() as session:
            for record in records:
                if not isinstance(record, dict):
                    continue
                zpa_id = str(record.get(defn.id_field, ""))
                if not zpa_id:
                    continue

                new_hash = _hash(record)
                name = record.get(defn.name_field) or ""

                existing = (
                    session.query(ZPAResource)
                    .filter_by(
                        tenant_id=self.tenant_id,
                        resource_type=defn.resource_type,
                        zpa_id=zpa_id,
                    )
                    .first()
                )

                if existing is None:
                    session.add(
                        ZPAResource(
                            tenant_id=self.tenant_id,
                            resource_type=defn.resource_type,
                            zpa_id=zpa_id,
                            name=name,
                            raw_config=record,
                            config_hash=new_hash,
                            synced_at=run_start,
                            is_deleted=False,
                        )
                    )
                    pending_audit.append(
                        dict(
                            action="CREATE",
                            resource_type=defn.resource_type,
                            resource_id=zpa_id,
                            resource_name=name,
                        )
                    )
                    synced += 1
                else:
                    # Always update synced_at; only update data when changed
                    existing.synced_at = run_start
                    existing.is_deleted = False
                    if existing.config_hash != new_hash:
                        existing.name = name
                        existing.raw_config = record
                        existing.config_hash = new_hash
                        pending_audit.append(
                            dict(
                                action="UPDATE",
                                resource_type=defn.resource_type,
                                resource_id=zpa_id,
                                resource_name=name,
                            )
                        )
                        updated += 1
                    synced += 1

        # Session is closed — safe to write audit events now
        for evt in pending_audit:
            audit_service.log(
                product="ZPA",
                operation="import_config",
                status="SUCCESS",
                tenant_id=self.tenant_id,
                **evt,
            )

        return synced, updated

    def _mark_deleted(
        self,
        resource_types: Optional[List[str]],
        run_start: datetime,
        skip_types: frozenset = frozenset(),
    ) -> int:
        """Mark rows not touched in this sync run as deleted.

        Rows written during this run have synced_at == run_start.  Any row
        with synced_at < run_start was not returned by the API this time.

        skip_types are resource types whose fetch failed this run.  Their rows
        were not refreshed because nothing came back, not because the objects
        are gone, so they are left as they were.

        Migration candidates are excluded: they do not exist in the tenant, so
        the API will never return them and every import would otherwise flag
        them deleted.  Their NULL synced_at already fails the comparison; the
        source filter states the intent rather than resting on that.
        """
        deleted = 0
        type_filter = [
            t
            for t in (
                resource_types
                or [d.resource_type for d in RESOURCE_DEFINITIONS] + list(EXTRA_BY_TYPE)
            )
            if t not in skip_types
        ]
        pending_audit: list = []

        with get_session() as session:
            stale = (
                session.query(ZPAResource)
                .filter(
                    ZPAResource.tenant_id == self.tenant_id,
                    ZPAResource.resource_type.in_(type_filter),
                    ZPAResource.is_deleted == False,
                    ZPAResource.source == "tenant",
                    ZPAResource.synced_at < run_start,
                )
                .all()
            )
            for row in stale:
                row.is_deleted = True
                pending_audit.append(
                    dict(
                        resource_type=row.resource_type,
                        resource_id=row.zpa_id,
                        resource_name=row.name,
                    )
                )
                deleted += 1

        # Session is closed — safe to write audit events now
        for evt in pending_audit:
            audit_service.log(
                product="ZPA",
                operation="import_config",
                action="DELETE",
                status="SUCCESS",
                tenant_id=self.tenant_id,
                **evt,
            )

        return deleted
