"""Command-line interface for Da'at vault credentials."""

import argparse
import fcntl
import os
import sys
import tempfile
from pathlib import Path

from daat_vault import decrypt_bytes
from ssh_keys import VaultError, read_public_keys
from vault_format import edit_recipients, encrypt_record, load_yaml


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    encrypt = subcommands.add_parser("encrypt", help="store a credential as encrypted YAML")
    encrypt.add_argument("--description", required=True, help="public introduction for the record")
    encrypt.add_argument("--schema", required=True, type=Path, help="public JSON Schema in YAML")
    encrypt.add_argument("--output", required=True, type=Path, help="destination vault YAML file")
    encrypt.add_argument("--input", default="-", help="plaintext YAML path or - for stdin")
    encrypt.add_argument("--recipient", action="append", type=Path, help="OpenSSH public key file")
    encrypt.add_argument("--replace", action="store_true", help="atomically replace an existing file")
    decrypt = subcommands.add_parser("decrypt", help="authenticate and read a credential")
    decrypt.add_argument("file", type=Path, help="vault YAML file")
    decrypt.add_argument("--identity", action="append", type=Path, help="SSH private key file")
    decrypt.add_argument("--field", help="select a single top-level field by its literal name")
    decrypt.add_argument("--raw", action="store_true", help="write a selected string exactly as stored")
    recipients = subcommands.add_parser("recipients", help="change authorized SSH recipients")
    actions = recipients.add_subparsers(dest="action", required=True)

    add = actions.add_parser("add", help="wrap the content key for new SSH recipients")
    add.add_argument("file", type=Path)
    add.add_argument("--recipient", action="append", required=True, type=Path)
    add.add_argument("--identity", action="append", type=Path)

    remove = actions.add_parser("remove", help="remove recipient entries without a private key")
    remove.add_argument("file", type=Path)
    remove.add_argument("--fingerprint", action="append", required=True)

    replace = actions.add_parser("replace", help="replace one SSH recipient atomically")
    replace.add_argument("file", type=Path)
    replace.add_argument("--fingerprint", action="append", required=True)
    replace.add_argument("--recipient", action="append", required=True, type=Path)
    replace.add_argument("--identity", action="append", type=Path)

    args = parser.parse_args(argv)
    if args.command == "decrypt" and args.raw and args.field is None:
        decrypt.error("--raw requires --field")
    if args.command == "recipients" and args.action == "replace":
        if len(args.fingerprint) != 1 or len(args.recipient) != 1:
            replace.error("supply exactly one --fingerprint and one --recipient")
    return args


def read_file(path, label):
    try:
        return path.expanduser().read_bytes()
    except OSError:
        raise VaultError(f"Could not read {label}.") from None


def write_record(destination, data, replace, expected=None):
    destination = destination.expanduser()
    try:
        # A directory lock serializes commits without leaving a lock file in Git.
        directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            if expected is not None and read_file(destination, "vault record") != expected:
                raise VaultError("Vault record changed during the update. Read it and retry.")
            with tempfile.NamedTemporaryFile(
                dir=destination.parent, prefix=".vault-", suffix=".tmp", delete=False
            ) as stream:
                temporary = Path(stream.name)
                try:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                    if replace:
                        os.replace(temporary, destination)
                    else:
                        os.link(temporary, destination)
                finally:
                    temporary.unlink(missing_ok=True)
        finally:
            os.close(directory)
    except FileExistsError:
        raise VaultError("Vault record already exists. Use --replace to overwrite it.") from None
    except OSError:
        raise VaultError("Could not write the vault record.") from None


def main(argv=None):
    args = arguments(argv)
    try:
        if args.command == "encrypt":
            schema = load_yaml(read_file(args.schema, "credential schema"), "credential schema")
            keys = read_public_keys(args.recipient)
            data = (
                sys.stdin.buffer.read()
                if args.input == "-"
                else read_file(Path(args.input), "credential plaintext")
            )
            encrypted = encrypt_record(data, args.description, schema, keys)
            write_record(args.output, encrypted, args.replace)
        elif args.command == "decrypt":
            plaintext = decrypt_bytes(
                args.file, identities=args.identity, field=args.field, raw=args.raw,
            )
            sys.stdout.buffer.write(plaintext)
            sys.stdout.buffer.flush()
        else:
            data = read_file(args.file, "vault record")
            keys = {} if args.action == "remove" else read_public_keys(args.recipient)
            updated = edit_recipients(
                data, args.action, keys, getattr(args, "fingerprint", None), getattr(args, "identity", None)
            )
            if updated != data:
                write_record(args.file, updated, replace=True, expected=data)
    except VaultError as error:
        print(f"vault: {error}", file=sys.stderr)
        return 1
    except (UnicodeError, OSError, RecursionError):
        print("vault: could not process the credential data.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
