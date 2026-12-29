"""Radar VPS maintenance: private backups, isolated restore drills and honest monitoring."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid
import tempfile


def compose(args, **kwargs):
    root = os.environ.get("RADAR_DEPLOY_DIR", "/opt/radar")
    return subprocess.run(
        [
            "docker",
            "compose",
            "--project-directory",
            root,
            "-f",
            root + "/compose.server.yml",
            "-f",
            root + "/compose.mcp.yml",
            *args,
        ],
        check=True,
        **kwargs,
    )


def postgres(command, **kwargs):
    return compose(["exec", "-T", "postgres", "sh", "-ec", command], **kwargs)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_archive(path):
    """Check the encrypted archive against the manifest generated at backup time."""
    if not path.name.endswith(".dump.cms") or not path.is_file():
        raise ValueError("Archive .dump.cms introuvable")
    manifest = json.loads(path.with_suffix(".json").read_text())
    size = path.stat().st_size
    if not size or size != manifest["bytes"] or digest(path) != manifest["sha256"]:
        raise ValueError("Taille ou empreinte SHA-256 différente du manifeste")
    return {
        "archive": str(path),
        "verified_bytes": size,
        "sha256": manifest["sha256"],
        "isolated_restore_before_encryption": manifest.get("restore_verified", False),
    }


def backup(folder, verify=False):
    certificate = Path(
        os.environ.get("RADAR_BACKUP_CERTIFICATE", "/etc/radar/backup-recipient.pem")
    )
    if not certificate.is_file():
        raise RuntimeError(
            "Certificat public de sauvegarde requis : RADAR_BACKUP_CERTIFICATE. Aucune archive non chiffrée ne sera conservée."
        )
    subprocess.run(
        ["openssl", "x509", "-in", str(certificate), "-noout"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    stamp = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    path = folder / ("radar-" + stamp + ".dump.cms")
    partial = path.with_suffix(".partial")
    try:
        with tempfile.TemporaryDirectory(
            prefix=".radar-backup-", dir=folder
        ) as temporary:
            dump = Path(temporary) / "database.dump"
            with dump.open("wb") as f:
                postgres(
                    'exec pg_dump --lock-wait-timeout=30s --format=custom -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                    stdin=subprocess.DEVNULL,
                    stdout=f,
                    timeout=600,
                )
            if not dump.stat().st_size:
                raise RuntimeError("Archive vide")
            with dump.open("rb") as f:
                postgres(
                    "exec pg_restore --list",
                    stdin=f,
                    stdout=subprocess.DEVNULL,
                    timeout=60,
                )
            if verify:
                _restore_dump(dump)
            subprocess.run(
                [
                    "openssl",
                    "cms",
                    "-encrypt",
                    "-binary",
                    "-aes-256-gcm",
                    "-outform",
                    "DER",
                    "-in",
                    str(dump),
                    "-out",
                    str(partial),
                    str(certificate),
                ],
                check=True,
                timeout=600,
            )
        partial.replace(path)
        now = datetime.now(timezone.utc).isoformat()
        manifest = {
            "created_at": now,
            "sha256": digest(path),
            "bytes": path.stat().st_size,
            "scope": "PostgreSQL uniquement",
            "encryption": "CMS AES-256-GCM",
            "certificate_sha256": digest(certificate),
            "restore_verified": verify,
        }
        if verify:
            manifest["restore_verified_at"] = now
        meta = path.with_suffix(".json")
        meta.write_text(json.dumps(manifest, indent=2))
        for file in [path, meta]:
            os.chmod(file, 0o600)
        verify_archive(path)
        remote = os.environ.get("RADAR_BACKUP_REMOTE", "")
        if remote:
            if remote.startswith("-") or ":" not in remote:
                raise ValueError("Destination SSH invalide")
            subprocess.run(
                ["rsync", "-a", "--", str(path), str(meta), remote],
                check=True,
                timeout=600,
            )
        print(
            json.dumps(
                {
                    "backup": str(path),
                    "encrypted": True,
                    "restore_verified": verify,
                    "offsite_copied": bool(remote),
                }
            )
        )
        return path
    finally:
        partial.unlink(missing_ok=True)


def _restore_dump(path):
    probe = "radar_restore_probe_" + uuid.uuid4().hex
    # The target is generated internally: no command can select the live database.
    created = False
    try:
        postgres(
            f'createdb -T template0 -U "$POSTGRES_USER" {probe}',
            stdin=subprocess.DEVNULL,
            timeout=30,
        )
        created = True
        with path.open("rb") as f:
            postgres(
                f'pg_restore --exit-on-error --no-owner --no-acl --single-transaction -U "$POSTGRES_USER" -d {probe}',
                stdin=f,
                stdout=subprocess.DEVNULL,
                timeout=600,
            )
        result = postgres(
            f'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d {probe} -Atc "SELECT version_num FROM alembic_version; SELECT count(*) FROM users; SELECT count(*) FROM workspaces;"',
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            timeout=30,
        )
        if len(result.stdout.splitlines()) < 3:
            raise RuntimeError("Schéma restauré incomplet")
    finally:
        if created:
            postgres(
                f'dropdb -U "$POSTGRES_USER" {probe}',
                stdin=subprocess.DEVNULL,
                timeout=30,
            )


def monitor(folder):
    alerts = []
    for service in [
        "backend",
        "frontend",
        "worker",
        "scheduler",
        "postgres",
        "redis",
        "mcp",
    ]:
        result = compose(
            ["ps", "--status", "running", "-q", service],
            stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            timeout=30,
        )
        if not result.stdout.strip():
            alerts.append(service + ": arrêté")
        else:
            inspected = json.loads(
                subprocess.check_output(
                    ["docker", "inspect", result.stdout.decode().strip()]
                )
            )[0]
            if (
                inspected.get("State", {}).get("Health", {}).get("Status")
                == "unhealthy"
            ):
                alerts.append(service + ": contrôle de santé en échec")
    # Use the same readiness endpoint checked during deployment.
    try:
        compose(
            ["exec", "-T", "backend", "python", "-c",
             "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health/ready', timeout=5).close()"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=15,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        alerts.append("Disponibilité PostgreSQL ou Redis en échec")
    try:
        worker = compose(
            ["exec", "-T", "worker", "celery", "-A", "app.workers.celery_app",
             "inspect", "ping", "--timeout=5"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, timeout=20,
        )
        if b"pong" not in worker.stdout:
            alerts.append("Aucun worker Celery ne répond")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        alerts.append("Contrôle du worker Celery en échec")
    dumps = sorted(folder.glob("radar-*.json"), key=lambda p: p.stat().st_mtime)
    now = datetime.now(timezone.utc)
    if (
        not dumps
        or (
            now
            - datetime.fromisoformat(json.loads(dumps[-1].read_text())["created_at"])
        ).total_seconds()
        > 36 * 3600
    ):
        alerts.append("Sauvegarde PostgreSQL absente ou âgée de plus de 36 h")
    verified = [
        json.loads(p.read_text())
        for p in dumps
        if json.loads(p.read_text()).get("restore_verified")
    ]
    if (
        not verified
        or (
            now - datetime.fromisoformat(verified[-1]["restore_verified_at"])
        ).total_seconds()
        > 8 * 86400
    ):
        alerts.append("Restauration isolée non vérifiée depuis 8 jours")
    usage = shutil.disk_usage(folder if folder.exists() else Path("/opt"))
    if usage.free / usage.total < 0.15:
        alerts.append("Disque : moins de 15 % disponibles")
    print(
        json.dumps(
            {"checked_at": now.isoformat(), "alerts": alerts}, ensure_ascii=False
        )
    )
    if alerts:
        raise SystemExit(1)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "drill", "monitor", "verify-archive"])
    parser.add_argument("archive", nargs="?", type=Path)
    parser.add_argument(
        "--directory",
        type=Path,
        default=Path("/opt/radar-deployment-backups/scheduled"),
    )
    args = parser.parse_args()
    if (args.action == "verify-archive") != (args.archive is not None):
        parser.error("Indiquer une archive uniquement avec verify-archive")
    if args.action == "verify-archive":
        try:
            result = verify_archive(args.archive)
        except (OSError, ValueError, KeyError) as error:
            raise SystemExit(f"Vérification de l’archive en échec : {error}") from None
        print(json.dumps(result, ensure_ascii=False))
    elif args.action == "backup":
        backup(args.directory)
    elif args.action == "monitor":
        monitor(args.directory)
    else:
        backup(args.directory, verify=True)


if __name__ == "__main__":
    main()
