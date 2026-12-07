"""Subproceso worker dedicado del motor CE3X v3.2 (arranque bajo demanda y protocolo JSON-lines)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from typing import Any

from core.ce3x.engine import run_ce3x_calculation
from core.ce3x.schemas import Ce3xNormalizedPayload


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description="CE3X v3.2 On-Demand Backend Worker")
    parser.add_argument(
        "--warmup",
        type=float,
        default=float(os.getenv("CE3X_STARTUP_WARMUP_SECONDS", "0.25")),
        help="Tiempo de calentamiento/inicialización antes de aceptar la primera solicitud.",
    )
    args = parser.parse_args()

    stopping = False

    def _handle_sigterm(_signum: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _handle_sigterm)

    if args.warmup > 0:
        time.sleep(args.warmup)

    _emit(
        {
            "event": "ready",
            "pid": os.getpid(),
            "engine_mode": os.getenv("CE3X_ENGINE_MODE", "auto"),
        }
    )

    for raw_line in sys.stdin:
        if stopping:
            break
        line = raw_line.strip()
        if not line:
            continue

        req_id = None
        try:
            msg = json.loads(line)
            if msg.get("command") == "shutdown":
                _emit({"event": "shutting_down", "pid": os.getpid()})
                break

            req_id = msg.get("request_id")
            engine_mode = msg.get("engine_mode", "auto")
            output_dir = msg.get("output_dir")

            if msg.get("payload") is not None:
                target = Ce3xNormalizedPayload.model_validate(msg["payload"])
            elif msg.get("cex_path"):
                target = msg["cex_path"]
            else:
                raise ValueError("La solicitud debe incluir 'payload' o 'cex_path'.")

            res = run_ce3x_calculation(
                target,
                engine_mode=engine_mode,
                output_dir=output_dir,
            )
            _emit(
                {
                    "request_id": req_id,
                    "ok": True,
                    "result": res.model_dump(mode="json"),
                }
            )
        except Exception as exc:
            _emit(
                {
                    "request_id": req_id,
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    return 0


if __name__ == "__main__":
    sys.exit(main())
