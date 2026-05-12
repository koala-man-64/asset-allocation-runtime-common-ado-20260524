from __future__ import annotations

import logging
import os
import threading
import time
from typing import Callable

from azure.identity import DefaultAzureCredential, ManagedIdentityCredential


logger = logging.getLogger(__name__)
_TOKEN_REFRESH_SKEW_SECONDS = 60.0
_MANAGED_IDENTITY_CONTEXT_ENV_NAMES = (
    "IDENTITY_ENDPOINT",
    "MSI_ENDPOINT",
    "CONTAINER_APP_NAME",
    "CONTAINER_APP_JOB_NAME",
    "CONTAINER_APP_REPLICA_NAME",
    "CONTAINER_APP_JOB_EXECUTION_NAME",
)


def _strip_or_none(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _is_managed_identity_context() -> bool:
    return any(_strip_or_none(os.environ.get(name)) for name in _MANAGED_IDENTITY_CONTEXT_ENV_NAMES)


def build_access_token_provider(scope: str) -> Callable[[], str]:
    resolved_scope = _strip_or_none(scope)
    if not resolved_scope:
        raise ValueError("API gateway bearer auth requires a non-empty scope.")

    managed_identity_client_id = _strip_or_none(os.environ.get("AZURE_CLIENT_ID"))
    if managed_identity_client_id and _is_managed_identity_context():
        credential = ManagedIdentityCredential(client_id=managed_identity_client_id)
        logger.info(
            "Configured API gateway bearer auth with ManagedIdentityCredential for deployed managed identity context."
        )
    else:
        credential_kwargs: dict[str, object] = {"exclude_interactive_browser_credential": True}
        if managed_identity_client_id:
            credential_kwargs["managed_identity_client_id"] = managed_identity_client_id
        credential = DefaultAzureCredential(**credential_kwargs)
        logger.info("Configured API gateway bearer auth with DefaultAzureCredential.")

    token_lock = threading.Lock()
    cached_token: str | None = None
    cached_expires_on = 0.0

    def get_token() -> str:
        nonlocal cached_token, cached_expires_on
        now = time.time()
        with token_lock:
            if cached_token and (cached_expires_on - now) > _TOKEN_REFRESH_SKEW_SECONDS:
                return cached_token

            access_token = credential.get_token(resolved_scope)
            token_value = str(getattr(access_token, "token", "") or "").strip()
            if not token_value:
                raise RuntimeError(
                    f"API gateway token acquisition returned an empty token for scope {resolved_scope!r}."
                )

            cached_token = token_value
            cached_expires_on = float(getattr(access_token, "expires_on", 0.0) or 0.0)
            logger.info("Refreshed API gateway bearer token for scope=%s", resolved_scope)
            return cached_token

    return get_token

