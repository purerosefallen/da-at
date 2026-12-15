# Vault Recipients

This directory holds one OpenSSH public key per registered name. A file
`<name>.pub` contains the canonical key type and Base64 key blob on one line.
Register your own existing SSH public key under your GitHub username when
setting up an instance. Keep instance keys out of the template.

Encryption copies the canonical key into each authorized entry alongside
its name and SHA-512 key identifier. Keep each name bound to the same key.
For rotation, register a new name and use `recipients replace` on the
authorized records. Verify access before retiring the old key.

- [Register and select recipients](../crypt/README.md#registering-recipients)
- [Vault record format](../README.md#record-format)
