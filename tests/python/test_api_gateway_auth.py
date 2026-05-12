from __future__ import annotations

from types import SimpleNamespace

import pytest

import asset_allocation_runtime_common.api_gateway_auth as auth


_AUTH_ENV_NAMES = (
    "AZURE_CLIENT_ID",
    "IDENTITY_ENDPOINT",
    "MSI_ENDPOINT",
    "CONTAINER_APP_NAME",
    "CONTAINER_APP_JOB_NAME",
    "CONTAINER_APP_REPLICA_NAME",
    "CONTAINER_APP_JOB_EXECUTION_NAME",
)


def _clear_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _AUTH_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def test_deployed_managed_identity_context_uses_explicit_user_assigned_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv("AZURE_CLIENT_ID", "client-id-123")
    monkeypatch.setenv("CONTAINER_APP_JOB_NAME", "bronze-quiver-job")
    instances: list[FakeManagedIdentityCredential] = []

    class FakeManagedIdentityCredential:
        def __init__(self, *, client_id: str) -> None:
            self.client_id = client_id
            self.scopes: list[str] = []
            instances.append(self)

        def get_token(self, scope: str) -> SimpleNamespace:
            self.scopes.append(scope)
            return SimpleNamespace(token="managed-token", expires_on=10_000.0)

    class UnexpectedDefaultAzureCredential:
        def __init__(self, **_kwargs: object) -> None:
            raise AssertionError("DefaultAzureCredential should not be used in deployed managed identity context.")

    monkeypatch.setattr(auth, "ManagedIdentityCredential", FakeManagedIdentityCredential)
    monkeypatch.setattr(auth, "DefaultAzureCredential", UnexpectedDefaultAzureCredential)
    monkeypatch.setattr(auth.time, "time", lambda: 1_000.0)

    provider = auth.build_access_token_provider("api://asset-allocation/.default")

    assert provider() == "managed-token"
    assert provider() == "managed-token"
    assert len(instances) == 1
    assert instances[0].client_id == "client-id-123"
    assert instances[0].scopes == ["api://asset-allocation/.default"]


def test_local_context_uses_default_credential_and_passes_managed_identity_client_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv("AZURE_CLIENT_ID", "client-id-456")
    instances: list[FakeDefaultAzureCredential] = []

    class UnexpectedManagedIdentityCredential:
        def __init__(self, **_kwargs: object) -> None:
            raise AssertionError("ManagedIdentityCredential should not be used outside deployed context.")

    class FakeDefaultAzureCredential:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs
            instances.append(self)

        def get_token(self, scope: str) -> SimpleNamespace:
            return SimpleNamespace(token=f"default-token:{scope}", expires_on=10_000.0)

    monkeypatch.setattr(auth, "ManagedIdentityCredential", UnexpectedManagedIdentityCredential)
    monkeypatch.setattr(auth, "DefaultAzureCredential", FakeDefaultAzureCredential)
    monkeypatch.setattr(auth.time, "time", lambda: 1_000.0)

    provider = auth.build_access_token_provider("api://asset-allocation")

    assert provider() == "default-token:api://asset-allocation"
    assert len(instances) == 1
    assert instances[0].kwargs == {
        "exclude_interactive_browser_credential": True,
        "managed_identity_client_id": "client-id-456",
    }


def test_missing_scope_fails_before_credential_construction(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_auth_env(monkeypatch)

    class UnexpectedCredential:
        def __init__(self, **_kwargs: object) -> None:
            raise AssertionError("Credential should not be constructed when scope is missing.")

    monkeypatch.setattr(auth, "ManagedIdentityCredential", UnexpectedCredential)
    monkeypatch.setattr(auth, "DefaultAzureCredential", UnexpectedCredential)

    with pytest.raises(ValueError, match="non-empty scope"):
        auth.build_access_token_provider("  ")


def test_token_cache_refreshes_only_inside_refresh_skew(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_auth_env(monkeypatch)
    now = 1_000.0
    token_values = iter(("token-1", "token-2"))
    token_calls: list[str] = []

    class FakeDefaultAzureCredential:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def get_token(self, scope: str) -> SimpleNamespace:
            token_calls.append(scope)
            return SimpleNamespace(token=next(token_values), expires_on=now + 120.0)

    monkeypatch.setattr(auth, "DefaultAzureCredential", FakeDefaultAzureCredential)
    monkeypatch.setattr(auth.time, "time", lambda: now)

    provider = auth.build_access_token_provider("api://asset-allocation")

    assert provider() == "token-1"
    assert provider() == "token-1"
    assert token_calls == ["api://asset-allocation"]

    now = 1_070.0
    assert provider() == "token-2"
    assert token_calls == ["api://asset-allocation", "api://asset-allocation"]


def test_empty_access_token_raises_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_auth_env(monkeypatch)

    class FakeDefaultAzureCredential:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def get_token(self, _scope: str) -> SimpleNamespace:
            return SimpleNamespace(token="  ", expires_on=10_000.0)

    monkeypatch.setattr(auth, "DefaultAzureCredential", FakeDefaultAzureCredential)

    provider = auth.build_access_token_provider("api://asset-allocation")

    with pytest.raises(RuntimeError, match="empty token"):
        provider()
