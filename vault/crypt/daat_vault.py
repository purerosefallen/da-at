"""Read authenticated credential records in process."""

import os
from pathlib import Path
from typing import Any

from ssh_keys import VaultError
from vault_format import dump_yaml, open_record, parse_record


IDENTITY_ENV = "DAAT_VAULT_IDENTITY"
PASSPHRASE_ENV = "DAAT_VAULT_PASSPHRASE"


def _decrypt(record_path, identities):
    try:
        data = Path(record_path).expanduser().read_bytes()
    except OSError:
        raise VaultError("Could not read vault record.") from None

    key_paths = [Path(identity) for identity in identities] if identities else None
    if not key_paths and (identity := os.environ.get(IDENTITY_ENV)):
        key_paths = [Path(identity)]
    passphrase = os.environ.get(PASSPHRASE_ENV)
    record, recipients = parse_record(data)
    token, value = open_record(
        record, recipients, key_paths,
        passphrase=passphrase.encode("utf-8") if passphrase is not None else None,
    )
    return token.payload, value


def decrypt_yaml(record_path, *, identities=None) -> dict[str, Any]:
    """Return the authenticated and schema-validated credential mapping."""
    _, value = _decrypt(record_path, identities)
    return value


def decrypt_bytes(record_path, *, identities=None, field=None, raw=False) -> bytes:
    """Return the original YAML, a top-level YAML field, or its exact string bytes."""
    if raw and field is None:
        raise VaultError("--raw requires --field.")
    plaintext, value = _decrypt(record_path, identities)
    if field is None:
        return plaintext
    if field not in value:
        raise VaultError("Requested top-level field is missing.")
    if not raw:
        return dump_yaml(value[field])
    if not isinstance(value[field], str):
        raise VaultError("--raw requires a string field.")
    return value[field].encode("utf-8")
