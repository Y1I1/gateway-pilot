import re
from types import TracebackType
from typing import Any, Self

import httpx

API_URL = "https://api.github.com"
API_VERSION = "2022-11-28"
PER_PAGE = 100

_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*)$")
_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")


class GitHubError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def validate_repo(repo: str) -> str:
    """Return ``repo`` if it is a safe ``OWNER/NAME``; raise ValueError otherwise."""
    owner, _, name = repo.partition("/")
    if not (_OWNER.match(owner) and _NAME.match(name) and name not in {".", ".."}):
        raise ValueError(f"not an OWNER/REPO name: {repo!r}")
    return repo


def validate_sha(sha: str) -> str:
    """Return ``sha`` if it is a full lowercase SHA-1 or SHA-256; raise ValueError otherwise."""
    if not _SHA.match(sha):
        raise ValueError(f"not a full commit SHA: {sha!r}")
    return sha


class GitHubClient:
    """Minimal GitHub REST client for the endpoints the gateway needs."""

    def __init__(self, token: str, *, base_url: str = API_URL, max_pages: int = 100) -> None:
        self._origin = httpx.URL(base_url)
        self._max_pages = max_pages
        self._http = httpx.Client(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
                "User-Agent": "review-gateway",
            },
            timeout=30.0,
            follow_redirects=False,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def pull_request(self, repo: str, number: int) -> dict[str, Any]:
        body = self._json(self._request("GET", f"/repos/{validate_repo(repo)}/pulls/{number}"))
        if not isinstance(body, dict):
            raise GitHubError(f"pull request #{number}: expected a JSON object")
        return body

    def reviews(self, repo: str, number: int) -> list[Any]:
        return self._paginate(f"/repos/{validate_repo(repo)}/pulls/{number}/reviews", {})

    def check_runs(self, repo: str, sha: str) -> list[Any]:
        """Latest check run per check name, so a re-run replaces the run it repeats."""
        path = f"/repos/{validate_repo(repo)}/commits/{validate_sha(sha)}/check-runs"
        return self._paginate(path, {"filter": "latest"}, items_key="check_runs")

    def create_status(
        self,
        repo: str,
        sha: str,
        *,
        state: str,
        description: str,
        context: str,
        target_url: str | None = None,
    ) -> None:
        payload = {"state": state, "description": description, "context": context}
        if target_url is not None:
            payload["target_url"] = target_url
        path = f"/repos/{validate_repo(repo)}/statuses/{validate_sha(sha)}"
        self._request("POST", path, json=payload)

    def _paginate(
        self, path: str, params: dict[str, str], *, items_key: str | None = None
    ) -> list[Any]:
        items: list[Any] = []
        url: str | httpx.URL = path
        query: dict[str, str] | None = {**params, "per_page": str(PER_PAGE)}
        for _ in range(self._max_pages):
            response = self._request("GET", url, params=query)
            body = self._json(response)
            if items_key is not None:
                body = body.get(items_key) if isinstance(body, dict) else None
            if not isinstance(body, list):
                raise GitHubError(f"GET {path}: expected a JSON list of items")
            items.extend(body)

            next_link = response.links.get("next", {}).get("url")
            if not next_link:
                return items
            # The next link (which uses /repositories/{id}/...) already carries the query.
            url, query = self._same_origin(next_link), None
        raise GitHubError(f"GET {path}: more than {self._max_pages} pages")

    def _same_origin(self, link: str) -> httpx.URL:
        url = httpx.URL(link)
        if (url.scheme, url.host, url.port) != (
            self._origin.scheme,
            self._origin.host,
            self._origin.port,
        ):
            raise GitHubError(f"refusing to follow pagination link to {url.host}")
        return url

    def _request(
        self,
        method: str,
        url: str | httpx.URL,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            response = self._http.request(method, url, params=params, json=json)
        except httpx.HTTPError as exc:
            raise GitHubError(f"{method} {url}: {exc}") from exc
        if not response.is_success:
            raise GitHubError(
                f"{method} {response.url.path}: HTTP {response.status_code} {_message(response)}",
                response.status_code,
            )
        return response

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise GitHubError(f"{response.url.path}: response is not JSON") from exc


def _message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.reason_phrase
    if isinstance(body, dict) and isinstance(body.get("message"), str):
        return str(body["message"])
    return response.reason_phrase
