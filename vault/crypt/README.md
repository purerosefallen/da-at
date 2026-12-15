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

## Registering Recipients

Register your own existing SSH public key under your GitHub username if you
have no recipient in the instance. Use the public key for the private key
you intend to use for decryption.

```sh
vault recipients register --name your-github-username --public-key ~/.ssh/id_ed25519.pub
```

When a requested recipient is missing and the user supplies their public key,
register the supplied file. With no `--name`, the tool uses the part of the
key comment before its first `@`. A comment of `alice@laptop` gives the name
`alice`. Supply `--name` if the comment has no valid name before an `@`.

```sh
vault recipients register --public-key /path/to/alice.pub
```

Review and commit the canonical public key in the
[recipient directory](../recipients/INDEX.md). Registering the same key under
the same name is safe to repeat. Each name and each key must be unique.
Supported keys are Ed25519, RSA of at least 2048 bits, and the NIST P-256,
P-384, and P-521 ECDSA keys.

## Encryption

```sh
vault encrypt --description "Bootstrap credentials for the reporting database" \
  --schema /path/to/public-schema.yaml \
  --recipient operator --recipient recovery \
  --output "$entry" < /path/to/authorized-plaintext-input.yaml
```

Use an existing parent directory for `--output`. Plaintext input defaults to
stdin. `--input FILE` reads an existing caller-supplied file. The tool accepts
`--input -` for an explicit stdin source. The output file contains encrypted
data and public metadata. An existing output is protected
unless the caller requests `--replace`, and the new record is published
atomically.

| Requested recipients | Arguments |
| --- | --- |
| Only yourself | Omit recipient arguments. |
| Exact list | Repeat `--recipient NAME` for each authorized recipient. |
| Yourself plus extra recipients | Repeat `--extra-recipient NAME` for each extra recipient. |

When your own name is needed, the tool tries `~/.ssh/id_ed25519.pub`,
`~/.ssh/id_ecdsa.pub`, and `~/.ssh/id_rsa.pub` in that order and uses the
first registered key it finds. Use `--self NAME` to select your own registered
key explicitly, including when it lives at a custom path. The explicit list
and extra-recipient arguments are mutually exclusive.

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
The tool reads private keys directly. It checks each embedded public key
against its identifier and wrapping parameters. Decryption works without the
recipient directory.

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

Run these commands only on explicit request from the user. Use names from
`recipients[].name` for existing entries and registered names for new ones.
The private key used by `add` or `replace` must belong to an existing recipient. If
`--identity` is omitted, the same default paths as decryption apply.

```sh
vault recipients add "$entry" --recipient new-reader \
  --identity /path/to/current-private-key
vault recipients remove "$entry" --name old-reader
vault recipients replace "$entry" --name old-reader \
  --recipient new-reader --identity /path/to/current-private-key
```

Repeat `--recipient` to add several recipients, or `--name` to remove
several. Adding an existing key leaves that entry as it is. Removal needs no
private key and keeps at least one recipient. Replacement changes one entry in
a single update. The commands keep the existing payload intact and report a
conflict if the file changes before their edit can be published. Agent
authorization and historical access are covered in the
[vault workflow](../README.md#recipient-changes).

## Migrating Existing Records

Register the exact public key of each existing recipient. Run the dry run for
every in-scope record before writing changes. The tool matches older inline
keys to unique registered names. For named records it verifies the SHA-512
identifier against the exact registered name before copying the canonical
OpenSSH key into `public_key`. Missing or conflicting mappings stop migration.
Update readers and rebuild images containing the library before publishing
migrated records.

```sh
vault recipients migrate "$entry" --dry-run
vault recipients migrate "$entry"
```

Migration uses the public metadata to update the recipient list in place and
preserves the protected header, IV, ciphertext, authentication tag, and each
recipient's wrapped key and ECDH parameters. Repeating migration on a
complete record verifies the registry and leaves its bytes intact.
Migrate a legacy record before using the
name-based recipient changes.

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
