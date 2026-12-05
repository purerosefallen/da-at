"""Validate, encrypt, and decrypt versioned vault YAML records."""

import base64
import binascii
import hashlib
import hmac
import json
import math
import re
from io import StringIO

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError
from jwcrypto import jwe
from referencing import Registry
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012
from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.events import AliasEvent, DocumentStartEvent

from ssh_keys import (
    ECDH_WRAP,
    RSA_WRAP,
    VaultError,
    as_jwk,
    ephemeral_curve,
    matching_identity,
    parse_public_key,
    public_line,
    recipient_id,
    wrapping_algorithm,
)


VERSION = 1
CONTENT_ALGORITHM = "A256GCM"
ALGORITHMS = [CONTENT_ALGORITHM, RSA_WRAP, ECDH_WRAP]
DRAFT_URI = Draft202012Validator.META_SCHEMA["$id"]
PAYLOAD_FIELDS = {"protected", "iv", "ciphertext", "tag"}
RECORD_FIELDS = {"version", "description", "schema", "payload", "recipients"}
COORDINATE_LENGTHS = {"X25519": 32, "P-256": 32, "P-384": 48, "P-521": 66}


def load_yaml(data, label):
    """Accept a single UTF-8 YAML 1.2 document with JSON-compatible values."""
    yaml = YAML(typ="safe", pure=True)
    yaml.allow_duplicate_keys = False
    try:
        text = data.decode("utf-8")
        for event in yaml.parse(text):
            if isinstance(event, AliasEvent):
                raise VaultError(f"{label} cannot use YAML aliases.")
            if isinstance(event, DocumentStartEvent) and event.version not in (None, (1, 2)):
                raise VaultError(f"{label} must use YAML 1.2.")
        value = yaml.load(text)
        validate_json_value(value, label)
        return value
    except (YAMLError, UnicodeError, ValueError, TypeError, RecursionError):
        raise VaultError(f"Invalid {label}. Expected a single UTF-8 YAML 1.2 document.") from None


def validate_json_value(value, label):
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise VaultError(f"{label} must use string mapping keys.")
            validate_json_value(child, label)
    elif isinstance(value, list):
        for child in value:
            validate_json_value(child, label)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise VaultError(f"{label} must use finite numbers.")
    elif not isinstance(value, (str, int, bool, type(None))):
        raise VaultError(f"{label} contains a value outside the JSON data model.")


def dump_yaml(value):
    yaml = YAML(typ="safe", pure=True)
    yaml.default_flow_style = False
    yaml.sort_base_mapping_type_on_output = False
    stream = StringIO()
    yaml.dump(value, stream)
    return stream.getvalue().encode("utf-8")


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def schema_validator(schema):
    if (
        not isinstance(schema, dict)
        or schema.get("type") != "object"
        or schema.get("additionalProperties") is not False
        or not nonempty_text(schema.get("description"))
    ):
        raise VaultError("Schema must describe an object and set additionalProperties to false.")
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not properties or any(
        not isinstance(field, dict) or not nonempty_text(field.get("description"))
        for field in properties.values()
    ):
        raise VaultError("Schema must supply a description for every top-level property.")

    try:
        Draft202012Validator.check_schema(schema)
        pending = [schema]
        while pending:
            node = pending.pop()
            if not isinstance(node, dict):
                continue
            if node.get("$schema", DRAFT_URI) not in (DRAFT_URI, DRAFT_URI + "#"):
                raise VaultError("Schema must use JSON Schema Draft 2020-12.")
            for keyword in ("$ref", "$dynamicRef"):
                if keyword in node and not node[keyword].startswith("#"):
                    raise VaultError("Schema references must be fragments in the same document.")
            pending.extend(DRAFT202012.subresources_of(node))
    except (SchemaError, RecursionError):
        raise VaultError("Invalid JSON Schema.") from None
    return Draft202012Validator(schema, registry=Registry())


def validated_plaintext(data, validator):
    value = load_yaml(data, "credential plaintext")
    try:
        validator.validate(value)
    except (ValidationError, Unresolvable, RecursionError, re.error):
        raise VaultError("Credential plaintext does not match its schema.") from None
    return value


def protected_header(description, schema):
    # The recipient list can be edited independently of the authenticated payload.
    manifest = {
        "version": VERSION,
        "description": description,
        "schema": schema,
    }
    canonical = json.dumps(
        manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")
    return {
        "enc": CONTENT_ALGORITHM,
        "cty": "application/yaml",
        "vault_manifest_sha256": hashlib.sha256(canonical).hexdigest(),
    }


def encrypt_record(data, description, schema, public_keys):
    if not nonempty_text(description):
        raise VaultError("Vault description must be nonempty.")
    validated_plaintext(data, schema_validator(schema))
    token = jwe.JWE(
        plaintext=data,
        protected=protected_header(description, schema),
        algs=ALGORITHMS,
        flattened=False,
    )
    recipients = add_jwe_recipients(token, public_keys)
    payload = json.loads(token.serialize())
    del payload["recipients"]
    return dump_yaml({
        "version": VERSION,
        "description": description,
        "schema": schema,
        "payload": payload,
        "recipients": recipients,
    })


def add_jwe_recipients(token, public_keys):
    """Wrap the current JWE content key for each supplied SSH public key."""
    for kid, (_, key) in sorted(public_keys.items()):
        try:
            token.add_recipient(as_jwk(key), header={"alg": wrapping_algorithm(key), "kid": kid})
        except (jwe.InvalidJWEData, ValueError, TypeError):
            raise VaultError("Could not encrypt for a recipient SSH public key.") from None
    return [
        {"public_key": public_keys[recipient["header"]["kid"]][0].decode("ascii"), **recipient}
        for recipient in json.loads(token.serialize())["recipients"]
        if recipient["header"]["kid"] in public_keys
    ]


def decode_base64url(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise VaultError("Invalid base64url field in vault record.")
    try:
        decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error):
        raise VaultError("Invalid base64url field in vault record.") from None
    if base64.urlsafe_b64encode(decoded).rstrip(b"=").decode("ascii") != value:
        raise VaultError("Noncanonical base64url field in vault record.")
    return decoded


def unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate header member")
    return value


def parse_payload(payload):
    if not isinstance(payload, dict) or payload.keys() != PAYLOAD_FIELDS:
        raise VaultError("Invalid JWE payload in vault record.")
    if len(decode_base64url(payload["iv"])) != 12 or len(decode_base64url(payload["tag"])) != 16:
        raise VaultError("Invalid JWE authentication parameters.")
    decode_base64url(payload["ciphertext"])
    try:
        header = json.loads(
            decode_base64url(payload["protected"]).decode("utf-8"), object_pairs_hook=unique_object
        )
    except (ValueError, UnicodeError, RecursionError):
        raise VaultError("Invalid JWE protected header.") from None
    if (
        not isinstance(header, dict)
        or header.keys() != {"enc", "cty", "vault_manifest_sha256"}
        or header["enc"] != CONTENT_ALGORITHM
        or header["cty"] != "application/yaml"
        or not isinstance(header["vault_manifest_sha256"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", header["vault_manifest_sha256"])
    ):
        raise VaultError("Invalid JWE protected header.")
    return header["vault_manifest_sha256"]


def parse_recipients(entries):
    if not isinstance(entries, list) or not entries:
        raise VaultError("Vault record must contain at least one recipient.")
    recipients = {}
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or entry.keys() != {"public_key", "header", "encrypted_key"}
            or not isinstance(entry["public_key"], str)
        ):
            raise VaultError("Invalid recipient in vault record.")
        key = parse_public_key(entry["public_key"].encode("utf-8"))
        line = public_line(key)
        kid = recipient_id(line)
        if entry["public_key"] != line.decode("ascii") or kid in recipients:
            raise VaultError("Vault recipient keys must be canonical and unique.")
        algorithm = wrapping_algorithm(key)
        header = entry["header"]
        expected_fields = {"alg", "kid", "epk"} if algorithm == ECDH_WRAP else {"alg", "kid"}
        if (
            not isinstance(header, dict)
            or header.keys() != expected_fields
            or header["kid"] != kid
            or header["alg"] != algorithm
        ):
            raise VaultError("Vault recipient header does not match its SSH public key.")
        wrapped_key = decode_base64url(entry["encrypted_key"])
        if algorithm == ECDH_WRAP:
            validate_ephemeral_key(header["epk"], ephemeral_curve(key))
            key_length = 40  # 32-byte AES key plus 8 bytes of AES Key Wrap overhead.
        else:
            key_length = (key.key_size + 7) // 8
        if len(wrapped_key) != key_length:
            raise VaultError("Invalid wrapped content key.")
        recipients[kid] = {"header": header, "encrypted_key": entry["encrypted_key"]}
    return recipients


def validate_ephemeral_key(epk, curve):
    if curve == "X25519":
        key_type, coordinates = "OKP", {"x"}
    else:
        key_type, coordinates = "EC", {"x", "y"}
    if (
        not isinstance(epk, dict)
        or epk.keys() != coordinates | {"kty", "crv"}
        or epk["kty"] != key_type
        or epk["crv"] != curve
        or any(len(decode_base64url(epk[name])) != COORDINATE_LENGTHS[curve] for name in coordinates)
    ):
        raise VaultError("Invalid JWE ephemeral public key.")


def parse_record(data):
    record = load_yaml(data, "vault record")
    if (
        not isinstance(record, dict)
        or record.keys() != RECORD_FIELDS
        or type(record["version"]) is not int
        or record["version"] != VERSION
        or not nonempty_text(record["description"])
    ):
        raise VaultError("Invalid or unsupported vault record.")
    digest = parse_payload(record["payload"])
    recipients = parse_recipients(record["recipients"])
    expected_digest = protected_header(record["description"], record["schema"])[
        "vault_manifest_sha256"
    ]
    if not hmac.compare_digest(digest, expected_digest):
        raise VaultError("Vault public metadata does not match its protected header.")
    return record, recipients


def open_record(record, recipients, identities):
    kid, key = matching_identity(identities, recipients)
    token = jwe.JWE(algs=ALGORITHMS)
    serialized = json.dumps({**record["payload"], "recipients": [recipients[kid]]})
    try:
        token.deserialize(serialized)
        token.decrypt(as_jwk(key))
    except (jwe.InvalidJWEData, ValueError, TypeError):
        raise VaultError("Vault decryption or ciphertext authentication failed.") from None

    value = validated_plaintext(token.payload, schema_validator(record["schema"]))
    return token, value


def decrypt_record(data, identities, field=None, raw=False):
    record, recipients = parse_record(data)
    token, value = open_record(record, recipients, identities)
    if field is None:
        return token.payload
    if field not in value:
        raise VaultError("Requested top-level field is missing.")
    if not raw:
        return dump_yaml(value[field])
    if not isinstance(value[field], str):
        raise VaultError("--raw requires a string field.")
    return value[field].encode("utf-8")


def edit_recipients(data, action, public_keys, fingerprints, identities):
    record, recipients = parse_record(data)
    removing = set(fingerprints or ())
    if removing - recipients.keys():
        raise VaultError("Requested SSH recipient fingerprint is not in the record.")
    adding = public_keys.keys() - recipients.keys()
    if action == "replace" and not adding:
        raise VaultError("The replacement SSH public key is already a recipient.")
    if not removing and not adding:
        return data
    if not (recipients.keys() - removing or adding):
        raise VaultError("A vault record must keep at least one recipient.")

    updated = [entry for entry in record["recipients"] if entry["header"]["kid"] not in removing]
    if adding:
        token, _ = open_record(record, recipients, identities)
        updated.extend(add_jwe_recipients(token, {kid: public_keys[kid] for kid in adding}))
    record["recipients"] = sorted(updated, key=lambda entry: entry["header"]["kid"])
    return dump_yaml(record)
