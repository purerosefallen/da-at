"""Command-line interface for Da'at vault credentials."""

import argparse
import fcntl
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from daat_vault import decrypt_bytes
from recipient_registry import own_name, registered_keys, registration, select_keys
from ssh_keys import VaultError
from vault_format import edit_recipients, encrypt_record, load_yaml, migrate_recipients


RECIPIENT_DIRECTORY = Path(__file__).resolve().parent.parent / "recipients"


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    encrypt = subcommands.add_parser("encrypt", help="store a credential as encrypted YAML")
    encrypt.add_argument("--description", required=True, help="public introduction for the record")
    encrypt.add_argument("--schema", required=True, type=Path, help="public JSON Schema in YAML")
    encrypt.add_argument("--output", required=True, type=Path, help="destination vault YAML file")
    encrypt.add_argument("--input", default="-", help="plaintext YAML path or - for stdin")
    selection = encrypt.add_mutually_exclusive_group()
    selection.add_argument("--recipient", action="append", help="registered recipient name")
    selection.add_argument("--extra-recipient", action="append", help="recipient added to your own name")
    encrypt.add_argument("--self", dest="own_name", help="your registered recipient name")
    encrypt.add_argument("--replace", action="store_true", help="atomically replace an existing file")
    decrypt = subcommands.add_parser("decrypt", help="authenticate and read a credential")
    decrypt.add_argument("file", type=Path, help="vault YAML file")
    decrypt.add_argument("--identity", action="append", type=Path, help="SSH private key file")
    decrypt.add_argument("--field", help="select a single top-level field by its literal name")
    decrypt.add_argument("--raw", action="store_true", help="write a selected string exactly as stored")
    recipients = subcommands.add_parser("recipients", help="manage registered and authorized SSH recipients")
    actions = recipients.add_subparsers(dest="action", required=True)

    register = actions.add_parser("register", help="register an OpenSSH public key by name")
    register.add_argument("--public-key", required=True, type=Path)
    register.add_argument("--name", help="defaults to the part of the SSH comment before @")

    migrate = actions.add_parser("migrate", help="verify and complete recipient names, SSH keys and hashes")
    migrate.add_argument("file", type=Path)
    migrate.add_argument("--dry-run", action="store_true", help="check the migration without writing")

    add = actions.add_parser("add", help="wrap the content key for new SSH recipients")
    add.add_argument("file", type=Path)
    add.add_argument("--recipient", action="append", required=True)
    add.add_argument("--identity", action="append", type=Path)

    remove = actions.add_parser("remove", help="remove recipient entries without a private key")
    remove.add_argument("file", type=Path)
    remove.add_argument("--name", action="append", required=True)

    replace = actions.add_parser("replace", help="replace one SSH recipient atomically")
    replace.add_argument("file", type=Path)
    replace.add_argument("--name", action="append", required=True)
    replace.add_argument("--recipient", action="append", required=True)
    replace.add_argument("--identity", action="append", type=Path)

    args = parser.parse_args(argv)
    if args.command == "decrypt" and args.raw and args.field is None:
        decrypt.error("--raw requires --field")
    if args.command == "encrypt" and args.recipient and args.own_name:
        encrypt.error("--self applies only to default and extra recipient selection")
    if args.command == "recipients" and args.action == "replace":
        if len(args.name) != 1 or len(args.recipient) != 1:
            replace.error("supply exactly one --name and one --recipient")
    return args


def read_file(path, label):
    try:
        return path.expanduser().read_bytes()
    except OSError:
        raise VaultError(f"Could not read {label}.") from None


@contextmanager
def directory_lock(path):
    # The lock serializes updates without leaving a lock file in Git.
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        yield
    finally:
        os.close(directory)


def publish_file(destination, data, replace):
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


def write_record(destination, data, replace, expected=None):
    destination = destination.expanduser()
    try:
        with directory_lock(destination.parent):
            if expected is not None and read_file(destination, "vault record") != expected:
                raise VaultError("Vault record changed during the update. Read it and retry.")
            publish_file(destination, data, replace)
    except FileExistsError:
        raise VaultError("Vault record already exists. Use --replace to overwrite it.") from None
    except OSError:
        raise VaultError("Could not write the vault record.") from None


def change_recipients(args):
    if args.action == "register":
        public_key = read_file(args.public_key, "SSH public key")
        with directory_lock(RECIPIENT_DIRECTORY):
            name, data = registration(public_key, args.name, registered_keys(RECIPIENT_DIRECTORY))
            if data is not None:
                publish_file(RECIPIENT_DIRECTORY / (name + ".pub"), data, replace=False)
        return

    data = read_file(args.file, "vault record")
    if args.action == "migrate":
        updated = migrate_recipients(data, registered_keys(RECIPIENT_DIRECTORY))
        if args.dry_run:
            print("Record can be migrated." if updated != data else "Record already includes verified names, public keys and hashes.")
            return
    else:
        keys, removing = {}, ()
        if args.action != "remove":
            keys = select_keys(registered_keys(RECIPIENT_DIRECTORY), args.recipient)
        if args.action != "add":
            removing = args.name
        updated = edit_recipients(data, args.action, keys, removing, getattr(args, "identity", None))
    if updated != data:
        write_record(args.file, updated, replace=True, expected=data)


def main(argv=None):
    args = arguments(argv)
    try:
        if args.command == "encrypt":
            schema = load_yaml(read_file(args.schema, "credential schema"), "credential schema")
            registry = registered_keys(RECIPIENT_DIRECTORY)
            names = args.recipient or [args.own_name or own_name(registry), *(args.extra_recipient or ())]
            keys = select_keys(registry, names)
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
            change_recipients(args)
    except VaultError as error:
        print(f"vault: {error}", file=sys.stderr)
        return 1
    except (UnicodeError, OSError, RecursionError):
        print("vault: could not process the credential data.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
