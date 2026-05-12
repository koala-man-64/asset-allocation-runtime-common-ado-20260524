from __future__ import annotations

import json
import logging
import sys

from asset_allocation_runtime_common.shared_core.logging_config import JsonFormatter
from asset_allocation_runtime_common.shared_core.redaction import REDACTED, redact_secrets, redact_text


def test_redact_secrets_handles_sensitive_keys_urls_and_bearer_tokens() -> None:
    payload = {
        "apiKey": "alpha-secret",
        "safe": "AAPL",
        "nested": {
            "url": "postgres://user:db-password@example.test/db?apiKey=query-secret",
            "header": "Authorization: Bearer bearer-secret",
        },
    }

    redacted = redact_secrets(payload)

    assert redacted["apiKey"] == REDACTED
    assert redacted["safe"] == "AAPL"
    serialized = json.dumps(redacted)
    assert "alpha-secret" not in serialized
    assert "db-password" not in serialized
    assert "query-secret" not in serialized
    assert "bearer-secret" not in serialized
    assert serialized.count(REDACTED) >= 4


def test_json_formatter_redacts_message_context_and_traceback() -> None:
    formatter = JsonFormatter()

    try:
        raise RuntimeError("provider failed with apiKey=traceback-secret")
    except RuntimeError:
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="request failed token=%s",
        args=("message-secret",),
        exc_info=exc_info,
        func="test",
    )
    record.context = {"Authorization": "Bearer context-secret", "symbol": "AAPL"}  # type: ignore[attr-defined]

    output = formatter.format(record)
    parsed = json.loads(output)

    assert parsed["symbol"] == "AAPL"
    assert "message-secret" not in output
    assert "context-secret" not in output
    assert "traceback-secret" not in output
    assert "token=" + REDACTED in parsed["message"]


def test_redact_text_keeps_non_secret_text_readable() -> None:
    assert redact_text("symbol=AAPL status=503") == "symbol=AAPL status=503"


def test_redact_secrets_handles_kalshi_headers_key_ids_and_private_keys() -> None:
    private_key = "-----BEGIN PRIVATE KEY-----\nkalshi-private\n-----END PRIVATE KEY-----"
    payload = {
        "KALSHI-ACCESS-KEY": "kalshi-access-key",
        "KALSHI-ACCESS-SIGNATURE": "kalshi-signature",
        "KALSHI-ACCESS-TIMESTAMP": "1772999120000",
        "key_id": "kalshi-key-id",
        "private_key_pem": private_key,
        "nested": {
            "error": (
                "failure KALSHI-ACCESS-KEY: kalshi-access-key "
                "KALSHI-ACCESS-SIGNATURE=kalshi-signature "
                f"private_key_pem={private_key}"
            )
        },
    }

    redacted = redact_secrets(payload)
    serialized = json.dumps(redacted)
    text = redact_text(
        "KALSHI-ACCESS-KEY=kalshi-access-key key_id=kalshi-key-id "
        "private_key_pem=-----BEGIN PRIVATE KEY-----kalshi-private-----END PRIVATE KEY-----"
    )

    assert redacted["KALSHI-ACCESS-KEY"] == REDACTED
    assert redacted["private_key_pem"] == REDACTED
    assert "kalshi-access-key" not in serialized
    assert "kalshi-signature" not in serialized
    assert "kalshi-key-id" not in serialized
    assert "kalshi-private" not in serialized
    assert "kalshi-access-key" not in text
    assert "kalshi-key-id" not in text
    assert "kalshi-private" not in text
