"""Back up or restore the bundled PostgreSQL and media services while web is stopped."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import secrets
import subprocess
import tarfile


def compose(*args, **kwargs):
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(["docker", "compose", *args], check=True, **kwargs)


def require_quiesced_services():
    active = compose("ps", "--status", "running", "--services", capture_output=True, text=True)
    if {"web", "proxy"}.intersection(active.stdout.splitlines()):
        raise RuntimeError("Stop web and proxy and ensure this Compose project has no other writers first.")


def validate_media(path):
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            name = PurePosixPath(member.name)
            if not name.parts or name.parts[0] != "media" or ".." in name.parts:
                raise RuntimeError("The media archive contains an invalid path.")
            if not (member.isfile() or member.isdir()):
                raise RuntimeError("The media archive must contain only regular files and directories.")


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def media_command(command, **kwargs):
    compose("run", "--rm", "--no-deps", "-T", "--entrypoint", "sh", "web", "-ec", command, **kwargs)


def validate_db_archive(path):
    with path.open("rb") as handle:
        compose("exec", "-T", "db", "pg_restore", "--list", stdin=handle, stdout=subprocess.DEVNULL)


def backup(directory):
    require_quiesced_services()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory = directory / f"bizsuite-{stamp}-{secrets.token_hex(4)}"
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    database = directory / "database.dump"
    media = directory / "media.tar.gz"
    with database.open("xb") as handle:
        compose(
            "exec", "-T", "db", "sh", "-ec",
            'pg_dump --format=custom --no-owner --no-acl -U "$POSTGRES_USER" "$POSTGRES_DB"',
            stdout=handle,
        )
    with media.open("xb") as handle:
        media_command("tar -czf - -C /app media", stdout=handle)
    validate_db_archive(database)
    validate_media(media)
    manifest = {path.name: digest(path) for path in (database, media)}
    (directory / "sha256.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Verified backup pair: {directory}")


def restore(database, media):
    require_quiesced_services()
    validate_db_archive(database)
    validate_media(media)
    manifest_file = database.parent / "sha256.json"
    if manifest_file.exists():
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        if any(digest(path) != manifest.get(path.name) for path in (database, media)):
            raise RuntimeError("Backup checksums do not match the manifest.")
    db_name = compose("exec", "-T", "db", "sh", "-ec", 'printf "%s" "$POSTGRES_DB"',
                      capture_output=True, text=True).stdout.strip()
    tables = compose(
        "exec", "-T", "db", "sh", "-ec",
        'psql -XAt -U "$POSTGRES_USER" "$POSTGRES_DB" -c "$1"', "sh",
        "SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')",
        capture_output=True, text=True,
    )
    if not db_name or tables.stdout.strip() != "0":
        raise RuntimeError("Restore requires a fresh PostgreSQL database.")
    media_command('test -z "$(ls -A /app/media)"', stdout=subprocess.DEVNULL)
    if input(f"Restore into fresh database {db_name!r}? Type the database name to continue: ") != db_name:
        raise RuntimeError("Restore cancelled.")
    with database.open("rb") as handle:
        compose(
            "exec", "-T", "db", "sh", "-ec",
            'pg_restore --single-transaction --no-owner --no-acl --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
            stdin=handle,
        )
    with media.open("rb") as handle:
        media_command("tar -xzf - -C /app", stdin=handle)
    print("Restore finished. Verify database records and PDFs before switching traffic to the restored project.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    backup_command = commands.add_parser("backup")
    backup_command.add_argument("directory", type=Path, nargs="?", default=Path("backups"))
    restore_command = commands.add_parser("restore")
    restore_command.add_argument("database", type=Path)
    restore_command.add_argument("media", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "backup":
            backup(args.directory)
        else:
            restore(args.database, args.media)
    except (EOFError, RuntimeError, OSError, subprocess.CalledProcessError, tarfile.TarError) as error:
        parser.exit(1, f"Recovery operation stopped. {error}\n")


if __name__ == "__main__":
    main()
