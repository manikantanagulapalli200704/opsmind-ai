"""Minimal container startup entrypoint.

When launched as root (for example on platforms with root-owned bind-mounted volumes),
this script prepares /app/data ownership for the unprivileged `opsmind` user while
preserving existing SQLite files and then permanently drops privileges before exec'ing
the FastAPI server.
"""

import os
from pathlib import Path
import pwd
import sys


def _prepare_volume_and_drop_privileges() -> None:
    if os.geteuid() != 0:
        return

    entry = pwd.getpwnam("opsmind")
    uid, gid = entry.pw_uid, entry.pw_gid

    db_path = Path(os.environ.get("SQLITE_DB_PATH", "/app/data/opsmind.db"))
    data_dir = db_path.parent
    data_dir.mkdir(parents=True, exist_ok=True)

    os.chown(data_dir, uid, gid)
    os.chmod(data_dir, 0o750)
    for item in data_dir.rglob("*"):
        if item.name == "lost+found":
            continue
        os.chown(item, uid, gid)
        if item.is_dir():
            os.chmod(item, 0o750)
        elif item.is_file():
            os.chmod(item, 0o640)

    os.environ["HOME"] = entry.pw_dir
    os.initgroups(entry.pw_name, gid)
    os.setgid(gid)
    os.setuid(uid)


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: docker-entrypoint.py <command> [args...]")
    _prepare_volume_and_drop_privileges()
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()
