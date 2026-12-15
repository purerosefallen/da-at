# Vault

Vault stores credentials as encrypted YAML in a Da'at instance. Each record
carries a public introduction, a schema for the plaintext, the encrypted
plaintext, and the entries for its authorized SSH public keys. Any one matching
private key can read the record.

- [Encryption and decryption tool](crypt/README.md)
- [Recipient directory](recipients/INDEX.md)
- [Credential storage paths](credentials/INDEX.md)

## Record Format

Each version 1 record is one YAML 1.2 document with these fields.

| Field | Contents |
| --- | --- |
| `version` | Format version `1`. |
| `description` | Public introduction to the credential and its purpose. |
| `schema` | A manually written JSON Schema for the plaintext, embedded as YAML. |
| `payload` | The JWE protected header, IV, ciphertext, and authentication tag. |
| `recipients` | One entry per authorized SSH key, with its registered `name`, canonical OpenSSH `public_key`, JWE `header`, and `encrypted_key`. |

The plaintext is a single UTF-8 YAML 1.2 object with JSON-compatible values.
Its schema uses JSON Schema Draft 2020-12, declares `type: object` and
`additionalProperties: false`, and supplies a nonempty `description` for the
object and each top-level property. Choose the required properties explicitly
and quote string values that YAML would otherwise resolve as another type.
Schema references are fragments in the same document. The introduction,
schema, path, recipient names, public keys and key hashes are visible to
anyone who can read the repository. Keep credentials out of public descriptions, schema literals,
defaults, and examples.

The tool uses one fresh content key and AES-256-GCM for the plaintext. JWE
wraps the content key separately for each recipient. It uses RSA-OAEP-256 for
RSA and ECDH-ES+A256KW for ECDSA or Ed25519. Ed25519 public and private keys
are converted to X25519 using libsodium. The JWE protected header authenticates
a SHA-256 digest of the record version, introduction, and schema. The digest
uses compact JSON with ASCII escapes and sorted object keys. Each recipient's
`header.kid` contains `SHA512:` followed by 128 lowercase hexadecimal digits,
computed from the decoded OpenSSH public key blob. The header carries the
wrapping algorithm and ephemeral public key for ECDH. The `public_key`
field stores the full OpenSSH type and Base64 blob from `recipients/<name>.pub`
without a comment or trailing newline. Each entry must match its key hash
and wrapping parameters. Decryption derives the key hash from the SSH
private key and authenticates the payload without a directory lookup.
Use the registry to check the name-to-key mapping during migration.
Recipient entries are independently editable, so removal can
operate on public metadata. See
[JWE](https://www.rfc-editor.org/rfc/rfc7516.html),
[JWA](https://www.rfc-editor.org/rfc/rfc7518.html), and
[X25519 in JOSE](https://www.rfc-editor.org/rfc/rfc8037.html).

The tool also reads two older version 1 layouts, inline public keys with
SHA-256 fingerprints and named recipients with SHA-512 hashes but no inline
keys. [Migrate older records](crypt/README.md#migrating-existing-records)
before editing recipients. All three layouts share the authenticated payload
format. Keep a single layout per record.

## Encryption

Follow the user's delivery instructions and the
[credential storage defaults](../AGENTS.md#working-with-credentials).
Confirm the intended recipient can use the selected private key before
creating the service credential when possible. If your own recipient is
missing, register your existing SSH public key under your GitHub username.
Register a supplied public key for a missing recipient using the
[tool instructions](crypt/README.md#registering-recipients).

1. Choose a stable path from the [credential storage paths](credentials/INDEX.md)
   and create its parent directory.
2. Write the public schema and prepare the public introduction. Provide the
   plaintext YAML at runtime through stdin or an existing authorized input file.
3. Run `encrypt` and commit the resulting YAML. The default is your own
   registered key only. Pass `--recipient NAME` for an exact list or
   `--extra-recipient NAME` for your key plus the listed recipients.
   Record a relative Markdown link and, when useful, the field name in
   authorized knowledge or worklogs.

Use this workflow for credentials selected for Vault storage during authorized
knowledge maintenance. Generate a new credential while writing a worklog only
when the user explicitly requests it. A worklog can reference a credential
created during the underlying task.

Review the recipient names and public metadata before committing. Use Git's
write controls and history to establish who wrote the record.

## Recipient Changes

An agent changes recipients only at the user's explicit request. Use the
[recipient commands](crypt/README.md#recipient-changes) to add, remove, or
replace an existing recipient. Adding or replacing unlocks the record once
with a current recipient's SSH private key, authenticates the YAML, and wraps
its content key for each new public key. Removing deletes the identified
recipient entries directly and keeps at least one recipient. All three
operations preserve the encrypted payload and the other recipients' entries.
Use a fresh service credential when revoking access, because Git history
retains copies decryptable by historical recipients.

## Decryption

Run `decrypt` with a matching SSH private key. With no `--field` the tool
outputs the original YAML, including its formatting. Use `--field NAME` for
one top-level field, and add `--raw` for its exact string value. The tool
authenticates the complete ciphertext and validates the schema before it writes
any plaintext. Errors go to stderr and return a nonzero status.

Knowledge tools can use the [Python library](crypt/README.md#python-library)
to retrieve a mapping in process. The CLI and the library use the same
credential authentication, Schema validation, and SSH identity settings.

When supplying a credential to a command, prefer a quoted command substitution
for a string value. Check its exit status before starting the consuming command.
Use the program's stdin or environment interface to avoid putting the value in
its arguments. Keep shell tracing disabled and avoid printing decrypted results
to worklogs or command transcripts. Here `vault` is the shell function from
the [tool README](crypt/README.md).

```sh
(
  set +x
  token="$(vault decrypt "$entry" --field token --raw)" &&
    SERVICE_TOKEN="$token" service-client
)
```

Command substitution strips trailing line feeds and cannot carry NUL bytes.
For an exact string with trailing line feeds, append a sentinel after a
successful decryption, then remove that sentinel when writing to the consumer's
stdin. For binary values containing NUL bytes, pipe the raw field straight into
a consumer that reads and validates its input before acting, and check pipeline
failure. The tool also accepts YAML block strings for multiline text.
