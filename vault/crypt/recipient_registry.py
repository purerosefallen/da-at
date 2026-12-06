"""Resolve names to SSH public keys in the instance's recipient directory."""

from pathlib import Path

from ssh_keys import (
    DEFAULT_KEYS,
    VaultError,
    parse_public_key,
    present,
    public_line,
    recipient_id,
    recipient_name,
)


def registered_keys(directory):
    keys = {}
    names = set()
    identifiers = set()
    for path in sorted(directory.iterdir()):
        if path.suffix != ".pub":
            continue
        name = recipient_name(path.stem)
        data = path.read_bytes()
        key = parse_public_key(data)
        line = public_line(key)
        if path.is_symlink() or data != line + b"\n":
            raise VaultError("Registered SSH public keys must use canonical OpenSSH files.")
        kid = recipient_id(line)
        if name.casefold() in names or kid in identifiers:
            raise VaultError("Registered recipient names and SSH public keys must be unique.")
        keys[name] = key
        names.add(name.casefold())
        identifiers.add(kid)
    return keys


def registration(data, name, keys):
    key = parse_public_key(data)
    if name is None:
        parts = data.strip().split(None, 2)
        comment = parts[2].partition(b"@") if len(parts) == 3 else (b"", b"", b"")
        try:
            name = recipient_name(comment[0].decode("utf-8") if comment[1] else "")
        except (VaultError, UnicodeError):
            raise VaultError("Could not infer a recipient name from the SSH comment. Supply --name.") from None
    name = recipient_name(name)
    line = public_line(key)
    for existing, existing_key in keys.items():
        same_key = public_line(existing_key) == line
        if existing == name and same_key:
            return name, None
        if existing.casefold() == name.casefold():
            raise VaultError("A recipient with this name is already registered.")
        if same_key:
            raise VaultError("This SSH public key is already registered under another name.")
    return name, line + b"\n"


def own_name(keys):
    names = {recipient_id(public_line(key)): name for name, key in keys.items()}
    directory = Path.home() / ".ssh"
    for basename in DEFAULT_KEYS:
        path = directory / (basename + ".pub")
        if present(path):
            key = parse_public_key(path.read_bytes())
            name = names.get(recipient_id(public_line(key)))
            if name is not None:
                return name
    raise VaultError("No registered local SSH public key. Register your key or supply --self.")


def select_keys(keys, names):
    selected = {}
    for name in names:
        recipient_name(name)
        if name not in keys:
            raise VaultError(f"Recipient '{name}' is not registered. Use recipients register.")
        selected[name] = keys[name]
    return selected
