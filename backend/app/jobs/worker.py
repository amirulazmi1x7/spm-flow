"""Worker process: `python -m app.jobs.worker --types mark_answer`.

docker-compose runs two of these from the backend image:
  worker-marking    --types mark_answer
  worker-ingestion  --types extract_paper,embed_textbook

Skeleton only: the loop starts, logs and stops cleanly. Claiming jobs with
`FOR UPDATE SKIP LOCKED`, leases and retries are added in `jobs/queue.py`
(schedule: Dec 2).
"""

import argparse
import logging
import signal
import socket
import time

from app.core.config import get_settings

log = logging.getLogger("worker")

JOB_TYPES = {"mark_answer", "extract_paper", "embed_textbook"}
POLL_SECONDS = 1.0


def parse_types(raw: str) -> set[str]:
    types = {t.strip() for t in raw.split(",") if t.strip()}
    unknown = types - JOB_TYPES
    if not types or unknown:
        raise argparse.ArgumentTypeError(
            f"unknown job type(s): {', '.join(sorted(unknown)) or '(none)'}; "
            f"expected some of {', '.join(sorted(JOB_TYPES))}"
        )
    return types


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--types", type=parse_types, required=True,
                        help="comma-separated job types this worker runs")
    args = parser.parse_args(argv)
    get_settings()  # fail at startup on a bad config, like the API

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    worker_id = f"{socket.gethostname()}:{'+'.join(sorted(args.types))}"
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    log.info("worker %s started (job queue not implemented yet)", worker_id)
    while not stopping:
        time.sleep(POLL_SECONDS)
    log.info("worker %s stopped", worker_id)


if __name__ == "__main__":
    main()
