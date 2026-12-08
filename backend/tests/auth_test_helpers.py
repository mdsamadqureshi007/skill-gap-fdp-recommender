"""Shared authentication helpers for backend integration test suites."""

from app.services.auth_service import create_admin_user


class AuthenticatedClientWrapper:
    """Thin test-client wrapper that injects the logged-in X-CSRF-Token on state-changing calls."""

    def __init__(self, inner_client, csrf_token: str):
        self._client = inner_client
        self.csrf_token = csrf_token

    def _with_csrf(self, method: str, kwargs: dict) -> dict:
        out = dict(kwargs)
        if method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            headers = dict(out.get("headers") or {})
            headers.setdefault("X-CSRF-Token", self.csrf_token)
            out["headers"] = headers
        return out

    def request(self, method: str, url: str, **kwargs):
        return self._client.request(method, url, **self._with_csrf(method, kwargs))

    def get(self, url: str, **kwargs):
        return self._client.get(url, **kwargs)

    def post(self, url: str, **kwargs):
        return self._client.post(url, **self._with_csrf("POST", kwargs))

    def put(self, url: str, **kwargs):
        return self._client.put(url, **self._with_csrf("PUT", kwargs))

    def delete(self, url: str, **kwargs):
        return self._client.delete(url, **self._with_csrf("DELETE", kwargs))


def login_as_admin(
    app,
    db_path: str,
    email: str = "test.admin@college.edu",
    password: str = "AdminPass123!",
    name: str = "Test Admin",
) -> AuthenticatedClientWrapper:
    """Provision a real admin user in SQLite and sign in via /api/auth/login."""
    create_admin_user(name=name, email=email, password=password, db_path=db_path)
    raw_client = app.test_client()
    res = raw_client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert res.status_code == 200, f"Test admin login failed: {res.get_data(as_text=True)}"
    csrf_token = res.get_json()["csrf_token"]
    return AuthenticatedClientWrapper(raw_client, csrf_token)
