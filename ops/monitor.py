"""Old Band VPS health checks. Run once per minute via systemd."""
import json
from pathlib import Path
import shutil
import subprocess
import time

STATE = Path("/var/lib/oldband-monitor/state.json")
HOST = "area.oldband.it"


def output(*args):
    return subprocess.check_output(args, text=True, timeout=6).strip()


def inspect_service(service):
    info = output("docker", "inspect", "-f", "{{.Id}} {{json .State}}",
                  f"oldband-{service}-1")
    container, data = info.split(" ", 1)
    return container, json.loads(data)


def diagnose():
    database, app, proxy = [inspect_service(name) for name in ("db", "app", "proxy")]
    for name, (_, state) in zip(("db", "app", "proxy"), (database, app, proxy)):
        if state["Status"] != "running" or state["Paused"]:
            return f"{name} fermo o sospeso", ""
    if database[1]["Health"]["Status"] != "healthy":
        return "PostgreSQL non pronto", ""
    status = app[1]["Health"]["Status"]
    if status == "starting":
        return "Avvio applicazione", ""
    try:
        body = output("curl", "--silent", "--show-error", "--fail", "--max-time", "5",
                      "--noproxy", "*", "--resolve", f"{HOST}:443:127.0.0.1",
                      f"https://{HOST}/health/")
        if json.loads(body).get("status") == "ok":
            return "OK", ""
    except (subprocess.CalledProcessError, ValueError, AttributeError):
        pass
    if status == "unhealthy":
        return "Applicazione non disponibile", app[0]
    return "HTTPS locale non disponibile", proxy[0]


def check(state, now):
    usage = shutil.disk_usage("/var/lib")
    low = usage.free < usage.total * 0.15
    if low or state.get("low"):
        print(f"Disco libero {usage.free / usage.total:.1%}")
    state["low"] = low
    try:
        reason, target = diagnose()
    except (OSError, subprocess.SubprocessError, KeyError, ValueError) as error:
        reason, target = f"Diagnostica incompleta: {error}", ""
    if reason != state.get("reason") or reason != "OK":
        print(reason)
    state["reason"] = reason
    if not target or target != state.get("target") or now - state.get("last", 0) > 100:
        state["count"] = 0
    state.update(target=target, last=now)
    if not target:
        return
    state["count"] += 1
    if state["count"] < 3 or now < state.get("retry", 0):
        return
    state.update(count=0, retry=now + 900)
    return target


def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    target = check(state, time.time())
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(STATE)
    if target and diagnose()[1] == target:
        print("Riavvio", target[:12], flush=True)
        subprocess.run(["docker", "restart", target], check=True, timeout=30)


if __name__ == "__main__":
    main()
