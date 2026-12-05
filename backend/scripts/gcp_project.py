"""The GCP project for a live run: GOOGLE_CLOUD_PROJECT, else your gcloud default project.

Never a command-line argument: the session log records the start of every command in
ai_log/, which is committed. Live runs still need an explicit flag (--live), so a project
in the environment can't start model calls by accident.
"""

import os
import shutil
import subprocess


def live_project() -> str:
    project = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
    if not project and shutil.which("gcloud"):
        project = subprocess.run(["gcloud", "config", "get-value", "project"],  # noqa: S603, S607
                                 capture_output=True, text=True, timeout=30).stdout.strip()
    if not project:
        raise SystemExit("No GCP project: set GOOGLE_CLOUD_PROJECT, or run `gcloud config set project`.")
    return project
