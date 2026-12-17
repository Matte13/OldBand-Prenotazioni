"""Run as root with --install on the Old Band Ubuntu VPS."""
import fcntl
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

ROOT = Path("/var/backups/oldband")
COMMAND = Path("/usr/local/sbin/oldband-backup")
SYSTEMD = Path("/etc/systemd/system")


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def db(*args, **kwargs):
    run("docker", "compose", "exec", "-T", "db", *args, **kwargs)


def verify(archive):
    name = "oldband_check_" + uuid.uuid4().hex
    db("createdb", "-U", "oldband", name)
    try:
        with archive.open("rb") as source:
            db("pg_restore", "-U", "oldband", "--exit-on-error", "-d", name, stdin=source)
        db("psql", "-U", "oldband", "-d", name, "-v", "ON_ERROR_STOP=1",
           "-c", "SELECT count(*) AS prenotazioni_ripristinate FROM agenda_booking")
    finally:
        db("dropdb", "-U", "oldband", name)
    print("Ripristino di prova riuscito")


def backup():
    os.chdir("/opt/oldband")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    ROOT.chmod(0o700)
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = datetime.now(timezone.utc)
        hourly = ROOT / now.strftime("hourly-%Y%m%d-%H%M%S-%f.dump")
        daily = ROOT / datetime.now().strftime("daily-%Y%m%d.dump")
        with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as out:
            temp = Path(out.name)
        try:
            with temp.open("wb") as target:
                db("pg_dump", "-U", "oldband", "-Fc", "oldband", stdout=target)
                os.fsync(target.fileno())
            with temp.open("rb") as source:
                db("pg_restore", "--file=/dev/null", stdin=source)
            if not daily.exists() or "--install" in sys.argv:
                verify(temp)
            temp.rename(hourly)
            if not daily.exists():
                os.link(hourly, daily)
        finally:
            temp.unlink(missing_ok=True)
        for prefix, hours in [("hourly", 48), ("daily", 720)]:
            cutoff = (now - timedelta(hours=hours)).timestamp()
            for path in ROOT.glob(prefix + "-*.dump"):
                if path.stat().st_mtime < cutoff:
                    path.unlink()
        print("Backup OK", hourly, hourly.stat().st_size, "byte")


def install():
    run("install", "-m", "700", script, COMMAND)
    (SYSTEMD / "oldband-backup.service").write_text(f"""[Unit]
Description=Backup PostgreSQL Old Band
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {COMMAND}
Nice=10
UMask=0077
""")
    (SYSTEMD / "oldband-backup.timer").write_text("""[Unit]
Description=Backup orario Old Band

[Timer]
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target
""")
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "--now", "oldband-backup.timer")
    run("systemctl", "list-timers", "oldband-backup.timer", "--no-pager")


if __name__ == "__main__":
    script = Path(__file__).resolve()
    os.umask(0o077)
    backup()
    if "--install" in sys.argv:
        install()
