"""A small read-only client for OpenProject's API v3 (HAL+JSON).

    client = OpenProjectClient("https://op.example.com", api_key)
    project = client.project("anthropology")          # id or identifier
    for wp in client.work_packages(project["id"]): ...

Authentication is HTTP basic with the user name ``apikey`` and the API token as the password
(My account → Access tokens → API in OpenProject). Collections are paged with ``offset``
(1-based page number) and ``pageSize``; `collection()` follows every page.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

import requests

DEFAULT_TIMEOUT = 30
PAGE_SIZE = 200


class OpenProjectError(RuntimeError):
    pass


def link_id(link) -> int | None:
    """The numeric id at the end of a HAL link ({"href": "/api/v3/work_packages/42"}), if any."""
    href = (link or {}).get("href") or ""
    m = re.search(r"/(\d+)$", href)
    return int(m.group(1)) if m else None


def formattable(value) -> str | None:
    """The raw text of a formattable field ({"format": "markdown", "raw": "..."}), or a plain value."""
    if isinstance(value, dict):
        raw = value.get("raw")
        return raw if raw else None
    return value if value not in ("", None) else None


def iso_minutes(duration) -> int | None:
    """Minutes in an ISO 8601 duration such as "PT1H30M" or "P1DT2H" (a day counts as 24 hours)."""
    if not duration:
        return None
    m = re.fullmatch(r"P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?",
                     str(duration))
    if not m:
        return None
    d, h, mi, s = (float(x) if x else 0.0 for x in m.groups())
    total = round(d * 1440 + h * 60 + mi + s / 60)
    return total or None


class OpenProjectClient:
    def __init__(self, base_url: str, api_key: str, *, session: requests.Session | None = None,
                 timeout: float = DEFAULT_TIMEOUT, page_size: int = PAGE_SIZE):
        if not base_url:
            raise OpenProjectError("No OpenProject URL (set OPENPROJECT_URL or pass --url).")
        if not api_key:
            raise OpenProjectError("No OpenProject API key (set OPENPROJECT_API_KEY).")
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.session.auth = ("apikey", api_key)
        self.session.headers.setdefault("Accept", "application/hal+json")
        self.timeout = timeout
        self.page_size = page_size
        self._schemas = {}

    # --- plumbing ---------------------------------------------------------------------

    def url(self, path: str) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            return path
        return urljoin(self.base_url + "/", path.lstrip("/"))

    def get(self, path: str, **params) -> dict:
        try:
            r = self.session.get(self.url(path), params=params or None, timeout=self.timeout)
        except requests.RequestException as e:
            raise OpenProjectError(f"Can't reach OpenProject at {self.base_url}: {e}") from e
        if r.status_code == 401:
            raise OpenProjectError("OpenProject refused the API key (401).")
        if r.status_code == 404:
            raise OpenProjectError(f"Not found in OpenProject (or not visible to this key): {path}")
        if r.status_code >= 400:
            try:
                msg = r.json().get("message")
            except ValueError:
                msg = r.text[:200]
            raise OpenProjectError(f"OpenProject error {r.status_code} on {path}: {msg}")
        try:
            return r.json()
        except ValueError as e:
            raise OpenProjectError(f"OpenProject sent something other than JSON for {path}") from e

    def collection(self, path: str, filters: list | None = None, **params):
        """Every element of a collection, page by page. `filters` is the API v3 filter list."""
        if filters is not None:
            params["filters"] = json.dumps(filters)
        page = 1
        while True:
            data = self.get(path, offset=page, pageSize=self.page_size, **params)
            elements = (data.get("_embedded") or {}).get("elements") or []
            yield from elements
            total = data.get("total", 0)
            if not elements or page * self.page_size >= total:
                return
            page += 1

    # --- resources --------------------------------------------------------------------

    def project(self, id_or_identifier) -> dict:
        return self.get(f"/api/v3/projects/{id_or_identifier}")

    def subprojects(self, project_id: int) -> list[dict]:
        return list(self.collection("/api/v3/projects",
                                    filters=[{"parent_id": {"operator": "=", "values": [str(project_id)]}}]))

    def work_packages(self, project_id: int) -> list[dict]:
        """The project's own work packages, open and closed (the default filter hides closed ones)."""
        out = []
        for wp in self.collection(f"/api/v3/projects/{project_id}/work_packages", filters=[]):
            if link_id((wp.get("_links") or {}).get("project")) in (None, project_id):
                out.append(wp)
        return out

    def relations(self, work_package_id: int) -> list[dict]:
        return list(self.collection(f"/api/v3/work_packages/{work_package_id}/relations"))

    def work_package_schema(self, project_id: int, type_id: int) -> dict:
        key = (project_id, type_id)
        if key not in self._schemas:
            self._schemas[key] = self.get(f"/api/v3/work_packages/schemas/{project_id}-{type_id}")
        return self._schemas[key]

    def project_schema(self) -> dict:
        if "project" not in self._schemas:
            self._schemas["project"] = self.get("/api/v3/projects/schema")
        return self._schemas["project"]


def custom_fields_by_name(schema: dict) -> dict[str, str]:
    """{lower-cased custom field name: "customFieldN"} from a work package or project schema."""
    return {str(v.get("name", "")).strip().lower(): k for k, v in schema.items()
            if k.startswith("customField") and isinstance(v, dict)}


def custom_value(resource: dict, field: str):
    """A custom field's value on a work package or project: option titles for list fields,
    raw text for long text, the plain value otherwise. None when unset."""
    links = resource.get("_links") or {}
    if field in links:
        link = links[field]
        if isinstance(link, list):
            titles = [l.get("title") for l in link if l.get("title")]
            return ", ".join(titles) or None
        return link.get("title") if isinstance(link, dict) and link.get("href") else None
    return formattable(resource.get(field))
