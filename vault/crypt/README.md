# Vault Tool

Encrypt credentials to one or more OpenSSH public keys and retrieve them with
a matching SSH private key. See the [vault workflow and format](../README.md).
The tool runs on macOS and Linux with Python 3.10 or later.

## Setup

Run from the repository root. Use your Homebrew Python on hosts that use it.

```sh
python3 -m venv vault/crypt/.venv
vault/crypt/.venv/bin/python -m pip install -r vault/crypt/requirements.txt
```

These examples use a shell function to invoke the tool from any directory.
Set `repo` to the absolute path of your instance.

```sh
vault() {
  "$repo/vault/crypt/.venv/bin/python" "$repo/vault/crypt/vault.py" "$@"
}
```

## Encryption

```sh
vault encrypt --description "Bootstrap credentials for the reporting database" \
  --schema /path/to/public-schema.yaml \
  --recipient /path/to/operator.pub --recipient /path/to/recovery.pub \
  --output "$entry" < /path/to/authorized-plaintext-input.yaml
```

Use an existing parent directory for `--output`. Plaintext input defaults to
stdin. `--input FILE` reads an existing caller-supplied file. The tool accepts
`--input -` for an explicit stdin source. The only file the encryption
command creates contains encrypted data. An existing output is protected
unless the caller requests `--replace`, and the new record is published
atomically.

Each `--recipient` takes one OpenSSH public key file. With no explicit
recipients, the tool uses the first existing file among
`~/.ssh/id_ed25519.pub`, `~/.ssh/id_ecdsa.pub`, and `~/.ssh/id_rsa.pub`.
Provide the full recipient list when sharing or changing access. Supported
keys are Ed25519, RSA of at least 2048 bits, and the NIST P-256, P-384, and
P-521 ECDSA keys. DSA, hardware-backed SSH key formats, and SSH certificates
produce an unsupported-key error.

For a runtime producer, supply the YAML through a pipe or another stdin source
without persisting plaintext in the instance. A compliant public schema looks
like this:

```yaml
type: object
description: Credentials used by the reporting service
properties:
  token:
    type: string
    description: API authentication token for the reporting service
required: [token]
additionalProperties: false
```

## Decryption

```sh
vault decrypt "$entry" --identity /path/to/ssh-private-key
vault decrypt "$entry" --field token --raw --identity /path/to/ssh-private-key
```

Repeat `--identity` to supply multiple candidate private keys. Without it the
tool uses the path in `DAAT_VAULT_IDENTITY`, or tries `~/.ssh/id_ed25519`,
`~/.ssh/id_ecdsa`, and `~/.ssh/id_rsa` when the variable is unset. It accepts
OpenSSH and PEM private keys of the supported types. Supply
`DAAT_VAULT_PASSPHRASE` for noninteractive decryption of a protected key.
Otherwise a protected key requires an interactive controlling terminal.
The tool opens key files directly.

The full output is the original YAML document. `--field` selects a literal
top-level name and writes its value as YAML. Add `--raw` to output an exact
string without an added newline. Errors produce a nonzero exit status and
no plaintext on stdout. Follow the [injection example](../README.md#decryption)
when sending the result to another command.

## Python Library

Add the instance's `vault/crypt` directory to the Python import path and
import `decrypt_yaml` and `VaultError` from `daat_vault`. Pass a path to the
encrypted record. The library authenticates the record, validates its
plaintext against the Schema, and returns a mapping. Select the fields your
tool needs from that mapping. The example in
[Knowledge maintenance](../../UPDATE_KNOWLEDGE.md#vault-references) shows the
repository-relative import and Docker wiring.

`decrypt_yaml(record_path, *, identities=None)` returns the parsed mapping.
`decrypt_bytes(record_path, *, identities=None, field=None, raw=False)`
returns bytes and backs the CLI. Both accept an iterable of private-key paths
in `identities` and use the same identity and passphrase environment variables.
A decryption failure raises `VaultError` with a diagnostic suitable for logs.

## Recipient Changes

Run these commands only on explicit request from the user. Copy a recipient
fingerprint from `recipients[].header.kid` in the record. The private key used
by `add` or `replace` must belong to a recipient already in the record. If
`--identity` is omitted, the same default paths as decryption apply.

```sh
vault recipients add "$entry" --recipient /path/to/new.pub \
  --identity /path/to/current-private-key
vault recipients remove "$entry" --fingerprint "$old_fingerprint"
vault recipients replace "$entry" --fingerprint "$old_fingerprint" \
  --recipient /path/to/new.pub --identity /path/to/current-private-key
```

Repeat `--recipient` to add several recipients, or `--fingerprint` to remove
several. Adding an existing key leaves that entry as it is. Removal needs no
private key and keeps at least one recipient. Replacement changes one entry in
a single update. The commands keep the existing payload intact and report a
conflict if the file changes before their edit can be published. Agent
authorization and historical access are covered in the
[vault workflow](../README.md#recipient-changes).

## Tests

```sh
vault/crypt/.venv/bin/python -m pip install \
  -r vault/crypt/requirements.txt -r vault/crypt/requirements-dev.txt
vault/crypt/.venv/bin/python -m pytest vault/crypt/tests
```

The suite requires OpenSSH's `ssh-keygen` to generate disposable keys. It covers
RSA at 2048, 3072, and 4096 bits, all three NIST ECDSA sizes, and Ed25519 in
OpenSSH and applicable PEM formats. Passphrase tests use a controlling terminal.
The CLI tests also cover recipient changes and ensure failed commands produce
no plaintext and preserve existing records.
