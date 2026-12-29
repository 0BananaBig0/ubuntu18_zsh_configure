"""Create and read the SSHFS user units managed by the EDA Zsh commands."""
import argparse
from ipaddress import IPv4Address
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


HOME = Path.home()
UNITS = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "systemd/user"
PREFIX = "sshfs-remote-eda-"


def absolute(value):
    if not re.fullmatch(r"/[A-Za-z0-9_./-]*", value) or ".." in value.split("/") or "//" in value:
        raise ValueError(f"expected a simple absolute path without '..': {value!r}")
    return Path(value)


def mapping(user, ip, remote, local):
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]*", user):
        raise ValueError(f"invalid SSH username: {user!r}")
    target = absolute(local)
    if target == Path("/") or target == HOME:
        raise ValueError("refusing to mount over / or your home directory")
    return f"{user}@{IPv4Address(ip)}:{absolute(remote)}", target


def overlaps(a, b):
    return a == b or a in b.parents or b in a.parents


def service_mapping(command, file):
    # systemd quotes whole words. Accept only literal values and %h paths.
    word = r"""[^\s"'\\$]+|"[^"\\$]+"|'[^'\\$]+'"""
    if not re.fullmatch(fr"(?:{word})(?:\s+(?:{word}))*", command):
        raise ValueError(f"unsupported ExecStart syntax in {file}")
    args = shlex.split(command)
    if args[0] != "/usr/bin/sshfs":
        raise ValueError(f"invalid ExecStart in {file}")
    # Only -o and -p take values. Keep them separate from grouped switches
    # and allow options after operands regardless of POSIXLY_CORRECT.
    operands, ports = [], set()
    words = iter(args[1:])
    for arg in words:
        if arg == "--":
            operands.extend(words)
            break
        if not arg.startswith("-"):
            operands.append(arg)
        elif arg.startswith("-p"):
            ports.add((arg[2:] or next(words, "")).lstrip("0"))
        elif arg.startswith("-o"):
            value = arg[2:] or next(words, "")
            if not value.strip() or value.startswith("-"):
                raise ValueError(f"invalid sshfs option value in {file}")
            for item in value.split(","):
                key, _, val = item.partition("=")
                if key.strip().lower() == "port":
                    ports.add(val.lstrip("0"))
        elif not re.fullmatch("-[Cdfs]+", arg):
            raise ValueError(f"invalid sshfs option in {file}: {arg}")
    port = ports.pop() if ports else "22"
    if ports or not re.fullmatch("[0-9]{1,5}", port) or int(port) > 65535:
        raise ValueError(f"invalid or conflicting sshfs port in {file}")
    if len(operands) != 2:
        raise ValueError(f"expected sshfs source and mount point in {file}")
    source, local = (arg.replace("%h", str(HOME)) for arg in operands)
    user, _, location = source.partition("@")
    ip, _, remote = location.partition(":")
    return (*mapping(user, ip, remote, local), port)


def discover():
    # Read only the literal sshfs command format used by these units. Never eval it.
    targets = {}
    ancestors = set()
    for file in sorted(UNITS.glob(PREFIX + "*.service")):
        text = re.sub(r"\\\n\s*", " ", file.read_text())
        section = None
        starts = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("["):
                section = line
            key, sep, value = line.partition("=")
            if sep and key.strip() == "ExecStart":
                if section != "[Service]":
                    raise ValueError(f"misplaced ExecStart in {file}")
                starts.append(value.strip())
        if len(starts) != 1 or not re.fullmatch(r"sshfs-remote-eda-[\w.-]+\.service", file.name):
            raise ValueError(f"invalid service: {file}")
        source, target, port = service_mapping(starts[0], file)
        if target in targets or target in ancestors or any(p in targets for p in target.parents):
            raise ValueError(f"conflicting mount in {file}")
        ancestors.update(target.parents)
        targets[target] = (file.name, source, port)
    return targets


def render(source, target, ip):
    key = absolute(str(HOME / ".ssh/id_ed25519"))
    return f"""[Unit]
Description=SSHFS mount to EDA workspace ({source})
Wants=network-online.target
After=network-online.target

[Service]
Type=forking
ExecCondition=:/usr/bin/awk -v dest={target} '$2 == dest {{ exit 1 }}' /proc/self/mounts
ExecCondition=/usr/bin/timeout 4 /usr/bin/bash -c 'grep -qm1 "^SSH-" < /dev/tcp/{ip}/22'
TimeoutStartSec=12
TimeoutStopSec=8
ExecStart=/usr/bin/sshfs \\
  -o reconnect -o BatchMode=yes -o ConnectTimeout=4 -o ConnectionAttempts=1 \\
  -o ServerAliveInterval=5 -o ServerAliveCountMax=2 \\
  -o IdentityFile={key} -o allow_other -o follow_symlinks \\
  -o uid={os.getuid()} -o gid={os.getgid()} \\
  {source} \\
  {target}

# eda-off may have already unmounted this path.
ExecStop=:/usr/bin/bash -c 'rows=$(grep -F " {target} " /proc/self/mounts); [[ -z "$rows" ]] && exit 0; [[ "$rows" == "{source} {target} fuse.sshfs "* && $(echo "$rows" | wc -l) == 1 ]] && exec /usr/bin/fusermount3 -u {target}'
Restart=no

[Install]
WantedBy=default.target
"""


def create():
    parser = argparse.ArgumentParser(prog="sshfs-create", allow_abbrev=False,
                                     description="Create an SSHFS user service without mounting now.")
    parser.add_argument("--ip", required=True, type=IPv4Address)
    parser.add_argument("--user", required=True, help="remote SSH username")
    for option in ("--remote_path", "--local_path"):
        parser.add_argument(option, required=True, help="absolute path using A-Z, a-z, 0-9, ./_-")
    parser.add_argument("--disenable", action="store_true", help="leave automatic startup disabled")
    args = parser.parse_args(sys.argv[2:])
    source, target = mapping(args.user, args.ip, args.remote_path, args.local_path)
    if any(overlaps(target, other) for other in discover()) or overlaps(target, UNITS):
        raise ValueError(f"conflicting mount path: {target}")

    # Check the kernel table before touching a possibly offline directory.
    for row in Path("/proc/self/mounts").read_text().splitlines():
        _, dest, kind, *_ = row.split()
        mount = Path(dest)
        if mount == target or target in mount.parents or (kind == "fuse.sshfs" and mount in target.parents):
            raise ValueError(f"conflicting live mount: {mount}")
    if any(p.is_symlink() for p in (*reversed(target.parents), target)):
        raise ValueError(f"symlink in mount path: {target}")
    if target.exists() and any(target.iterdir()):
        raise ValueError(f"mount directory is not empty: {target}")

    base = HOME / "remote_eda"
    label = target.relative_to(base) if base in target.parents else target.relative_to("/")
    file = UNITS / (PREFIX + "-".join(label.parts) + ".service")
    content = render(source, target, args.ip)
    # A dangling link would silently enable a freshly created disabled unit.
    if any(UNITS.glob("*.wants/" + file.name)) or any(UNITS.glob("*.requires/" + file.name)):
        raise ValueError(f"existing startup link for {file.name}")
    if file.exists() or file.is_symlink():
        raise ValueError(f"service already exists: {file}")
    target.mkdir(parents=True, exist_ok=True)
    UNITS.mkdir(parents=True, exist_ok=True)
    with file.open("x") as stream:
        stream.write(content)
    print(f"Created {file}", flush=True)
    command = ["daemon-reload"] if args.disenable else ["enable", file.name]
    try:
        subprocess.run(["systemctl", "--user", *command], check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"{error}\nUnit saved. Retry with systemctl --user {' '.join(command)}")


if __name__ == "__main__":
    try:
        if sys.argv[1:] in (["list"], ["list", "--ports"]):
            for path, (unit, src, port) in discover().items():
                # Existing shells read the rest of the line as the mount path.
                if sys.argv[-1] == "--ports":
                    print(unit, src, path, port)
                else:
                    print(unit, src, path)
        else:
            create()
    except (OSError, ValueError) as error:
        sys.exit(f"SSHFS: {error}")
