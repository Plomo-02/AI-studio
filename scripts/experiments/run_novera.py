"""One-command, budgeted Novera dev run with optional local Langfuse tracing."""

import argparse
import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

CONFIG = Path("config/novera-counselor.toml")


def campaign_spend(config):
    """Charge each newer attempt once, including unknown-cost reservations."""
    campaign = config["campaign"]
    reported = float(campaign["prior_reported_usd"])
    reserves = float(campaign["prior_unknown_reserves_usd"])
    root = Path(config["run"]["output_root"])
    for path in root.glob("*/provider-calls.json"):
        calls = json.loads(path.read_text(encoding="utf-8"))["calls"]
        for call in calls:
            if call.get("cost") is None:
                reserves += float(call.get("estimated_cost_usd") or 0)
            else:
                reported += float(call["cost"])
    return reported, reserves


def run_plan(config):
    reported, reserves = campaign_spend(config)
    limit = float(config["campaign"]["max_usd"])
    budget = float(config["run"]["budget_usd"])
    if min(reported, reserves) < 0 or budget <= 0 or limit <= 0 or reported + reserves + budget > limit:
        raise ValueError(
            f"Budget non disponibile: speso {reported:.6f} USD, riserve {reserves:.6f} USD, "
            f"nuova run {budget:.6f} USD, tetto {limit:.6f} USD"
        )
    return reported, reserves, budget, limit


def start_langfuse():
    if importlib.util.find_spec("langfuse") is None:
        raise RuntimeError("SDK Langfuse mancante: uv sync --locked --extra observability")
    docker = Path("/Applications/Docker.app/Contents/Resources/bin/docker")
    if not docker.is_file():
        raise RuntimeError("Docker Desktop non installato in /Applications")
    if subprocess.run([str(docker), "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        print("Avvio Docker Desktop e attendo il motore...", flush=True)
        subprocess.run(["open", "-a", "Docker"], check=True)
        for _ in range(60):
            if not subprocess.run(
                [str(docker), "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ).returncode:
                break
            time.sleep(2)
        else:
            raise RuntimeError("Docker Desktop non pronto: la run non è stata avviata")
    subprocess.run(["bash", "scripts/langfuse-local.sh", "up"], check=True)
    for _ in range(60):
        try:
            with urllib.request.urlopen("http://localhost:3000/api/public/health", timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(2)
    raise RuntimeError("Langfuse locale non pronto: la run non è stata avviata")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--plan", action="store_true", help="Controlla il budget senza chiamare modelli")
    args = parser.parse_args()
    config = tomllib.loads(args.config.read_text(encoding="utf-8"))
    if args.plan:
        reported, reserves, budget, limit = run_plan(config)
        print(
            json.dumps(
                {
                    "status": "ready",
                    "reported_usd": reported,
                    "unknown_reserves_usd": reserves,
                    "run_budget_usd": budget,
                    "campaign_limit_usd": limit,
                    "langfuse_local": config.get("trace", {}).get("langfuse_local", False),
                }
            )
        )
        return
    lock_path = Path(".cache/novera-counselor-run.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Un'altra run Novera è in corso") from None
        reported, reserves, budget, limit = run_plan(config)
        env = os.environ.copy()
        if config.get("trace", {}).get("langfuse_local", False):
            start_langfuse()
            env["RAG_TRACE_ENV_FILE"] = str(Path(".cache/langfuse/sdk.env").resolve())
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6]
        workspace = Path(config["run"]["workspace_root"]) / stamp
        output = Path(config["run"]["output_root"]) / stamp
        if workspace.exists() or output.exists():
            raise RuntimeError("Identificativo run già esistente")
        print(
            json.dumps(
                {
                    "workspace": str(workspace),
                    "output": str(output),
                    "budget_usd": budget,
                    "langfuse_local": bool(env.get("RAG_TRACE_ENV_FILE")),
                }
            ),
            flush=True,
        )
        subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.experiments.run_glm_counselor",
                "--workspace",
                str(workspace),
                "--output",
                str(output),
                "--budget-usd",
                str(budget),
                "--prior-reported-usd",
                str(reported),
                "--prior-unknown-reserves-usd",
                str(reserves),
                "--campaign-limit-usd",
                str(limit),
                "--live",
            ],
            env=env,
            check=True,
        )


if __name__ == "__main__":
    main()
