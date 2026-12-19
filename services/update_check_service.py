"""Update check service — polls GitHub releases so the web UI can flag a newer version."""

from typing import Optional

from cli.banner import VERSION

# Releases ship as the container deployment only; PyPI is no longer published.
RELEASES_URL = "https://api.github.com/repos/mpreissner/zs-config/releases/latest"
DEPLOY_ONELINER = (
    "curl -fsSL https://raw.githubusercontent.com/mpreissner/zs-config/main/deploy.sh | bash"
)

_REQUEST_TIMEOUT = 5

# Last successful answer. The login page is public, so requests read this rather
# than each one calling GitHub.
_latest: Optional[str] = None


def _parse_ver(v: str) -> tuple:
    v = v.lstrip("v")
    return tuple(int(x) for x in v.split("."))


def fetch_latest_version(timeout: float = _REQUEST_TIMEOUT) -> Optional[str]:
    """Return the latest published release version (no leading "v"), or None."""
    try:
        import requests

        resp = requests.get(
            RELEASES_URL,
            headers={"Accept": "application/vnd.github+json"},
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json()["tag_name"].lstrip("v")
    except Exception:
        return None


def refresh_latest_version() -> None:
    """Scheduled job. A failed fetch keeps the previous answer."""
    global _latest
    latest = fetch_latest_version()
    if latest:
        _latest = latest


def update_status() -> dict:
    try:
        available = _latest is not None and _parse_ver(_latest) > _parse_ver(VERSION)
    except ValueError:
        available = False
    return {"version": VERSION, "latest_version": _latest, "update_available": available}
