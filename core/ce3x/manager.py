"""Gestor de ciclo de vida bajo demanda y búfer de solicitudes para el motor CE3X v3.2.

Características:
- Arranque bajo demanda (scale-to-zero): el subproceso motor permanece apagado hasta que entra una solicitud.
- Tiempo de arranque / readiness handshake: espera a que el motor emita `{"event": "ready"}` antes de enviar solicitudes.
- Búfer FIFO acotado (`queue.Queue`) para absorber múltiples solicitudes concurrentes con backpressure (`Ce3xBufferFullError`).
- Concurrencia segura para macOS Apple Silicon (reserva al menos 2 núcleos para el SO).
- Auto-apagado por inactividad tras `idle_timeout_s` (30 segundos por defecto) sin solicitudes activas ni en cola.
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Optional
from uuid import uuid4

from core.ce3x.schemas import Ce3xCalculationResult, Ce3xNormalizedPayload


class Ce3xEngineState(str, Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"


class Ce3xBufferFullError(RuntimeError):
    """Se lanza cuando el búfer de solicitudes CE3X alcanza su capacidad máxima."""


class Ce3xEngineStartupError(RuntimeError):
    """Se lanza cuando el motor CE3X no completa su arranque dentro del tiempo límite."""


@dataclass
class _QueuedRequest:
    request_id: str
    payload: Optional[dict[str, Any]]
    cex_path: Optional[str]
    engine_mode: Literal["auto", "synthetic_cte", "wine_cli"]
    output_dir: Optional[str]
    future: Future[Ce3xCalculationResult]
    enqueued_at: float


class _WorkerSlot:
    """Encapsula un subproceso worker CE3X individual y su lock de E/S."""

    def __init__(self, proc: subprocess.Popen[str]) -> None:
        self.proc = proc
        self.io_lock = threading.Lock()
        self.pid = proc.pid

    def is_alive(self) -> bool:
        return self.proc.poll() is None

    def send_request(self, req: _QueuedRequest) -> Ce3xCalculationResult:
        with self.io_lock:
            if not self.is_alive() or self.proc.stdin is None or self.proc.stdout is None:
                raise RuntimeError("El subproceso worker CE3X no está activo.")
            wire_msg = {
                "request_id": req.request_id,
                "payload": req.payload,
                "cex_path": req.cex_path,
                "engine_mode": req.engine_mode,
                "output_dir": req.output_dir,
            }
            self.proc.stdin.write(json.dumps(wire_msg, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()

            response_line = self.proc.stdout.readline()
            if not response_line:
                raise RuntimeError("El subproceso worker CE3X cerró stdout inesperadamente.")
            resp = json.loads(response_line)
            if not resp.get("ok"):
                raise RuntimeError(resp.get("error") or "Error desconocido en worker CE3X.")
            return Ce3xCalculationResult.model_validate(resp["result"])

    def shutdown(self) -> None:
        with self.io_lock:
            if not self.is_alive():
                return
            try:
                if self.proc.stdin is not None:
                    self.proc.stdin.write(json.dumps({"command": "shutdown"}) + "\n")
                    self.proc.stdin.flush()
                    self.proc.stdin.close()
                self.proc.wait(timeout=3.0)
            except Exception:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2.0)
                except Exception:
                    self.proc.kill()


class Ce3xEngineManager:
    """Gestiona el arranque bajo demanda, el búfer de solicitudes y el auto-apagado por inactividad (30s)."""

    def __init__(
        self,
        *,
        idle_timeout_s: Optional[float] = None,
        startup_timeout_s: Optional[float] = None,
        startup_warmup_s: Optional[float] = None,
        buffer_maxsize: Optional[int] = None,
        max_workers: Optional[int] = None,
        watchdog_poll_s: float = 0.25,
    ) -> None:
        in_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
        self.idle_timeout_s = float(
            idle_timeout_s
            if idle_timeout_s is not None
            else os.getenv("CE3X_IDLE_TIMEOUT_SECONDS", "30.0")
        )
        self.startup_timeout_s = float(
            startup_timeout_s
            if startup_timeout_s is not None
            else os.getenv("CE3X_STARTUP_TIMEOUT_SECONDS", "15.0")
        )
        default_warmup = "0.05" if in_pytest else "0.35"
        self.startup_warmup_s = float(
            startup_warmup_s
            if startup_warmup_s is not None
            else os.getenv("CE3X_STARTUP_WARMUP_SECONDS", default_warmup)
        )
        self.buffer_maxsize = int(
            buffer_maxsize
            if buffer_maxsize is not None
            else os.getenv("CE3X_BUFFER_MAXSIZE", "64")
        )

        # Concurrencia dinámica respetando margen de seguridad de al menos 2 cores para el SO
        safe_cores = max(1, (os.cpu_count() or 4) - 2)
        requested_workers = int(
            max_workers
            if max_workers is not None
            else os.getenv("CE3X_MAX_WORKERS", str(min(2, safe_cores)))
        )
        self.max_workers = max(1, min(requested_workers, safe_cores))
        self._watchdog_poll_s = max(0.05, min(watchdog_poll_s, self.idle_timeout_s / 4.0 if self.idle_timeout_s > 0 else 0.25))

        self._buffer: queue.Queue[Optional[_QueuedRequest]] = queue.Queue(maxsize=self.buffer_maxsize)
        self._lifecycle_lock = threading.RLock()
        self._state: Ce3xEngineState = Ce3xEngineState.STOPPED
        self._workers: list[_WorkerSlot] = []
        self._worker_rr_idx = 0

        self._in_flight = 0
        self._total_requests_served = 0
        self._start_count = 0
        self._shutdown_count = 0
        self._last_activity_at: float = 0.0
        self._closed = False

        # Hilos despachadores (consumen el búfer FIFO y sirven en paralelo hasta max_workers)
        self._dispatcher_threads: list[threading.Thread] = []
        for idx in range(self.max_workers):
            t = threading.Thread(
                target=self._dispatcher_loop,
                name=f"ce3x-dispatcher-{idx + 1}",
                daemon=True,
            )
            t.start()
            self._dispatcher_threads.append(t)

        # Hilo watchdog para auto-apagado tras `idle_timeout_s` segundos de inactividad
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop,
            name="ce3x-idle-watchdog",
            daemon=True,
        )
        self._watchdog_thread.start()

    def _spawn_single_worker(self) -> _WorkerSlot:
        cmd = [
            sys.executable,
            "-m",
            "core.ce3x.worker_process",
            "--warmup",
            str(self.startup_warmup_s),
        ]
        env = os.environ.copy()
        repo_root = str(Path(__file__).resolve().parents[2])
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{repo_root}{os.pathsep}{existing_pp}" if existing_pp else repo_root

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )

        # Esperar handshake {"event": "ready"} respetando startup_timeout_s
        ready_box: dict[str, Any] = {}

        def _read_ready() -> None:
            assert proc.stdout is not None
            line = proc.stdout.readline()
            if line:
                try:
                    ready_box["msg"] = json.loads(line)
                except json.JSONDecodeError as exc:
                    ready_box["error"] = f"Respuesta de arranque inválida: {line!r} ({exc})"
            else:
                stderr_txt = proc.stderr.read() if proc.stderr else ""
                ready_box["error"] = f"El worker CE3X terminó antes de estar listo: {stderr_txt.strip()}"

        reader = threading.Thread(target=_read_ready, daemon=True)
        reader.start()
        reader.join(timeout=self.startup_timeout_s)

        if reader.is_alive() or ready_box.get("msg", {}).get("event") != "ready":
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except Exception:
                proc.kill()
            err = ready_box.get("error") or (
                f"Timeout de arranque del motor CE3X ({self.startup_timeout_s:.1f}s)."
            )
            raise Ce3xEngineStartupError(err)

        return _WorkerSlot(proc)

    def _ensure_engine_started(self) -> _WorkerSlot:
        """Arranca el pool de workers bajo demanda si está apagado y devuelve un slot listo."""
        with self._lifecycle_lock:
            alive_workers = [w for w in self._workers if w.is_alive()]
            if self._state == Ce3xEngineState.RUNNING and alive_workers:
                self._workers = alive_workers
                slot = self._workers[self._worker_rr_idx % len(self._workers)]
                self._worker_rr_idx += 1
                self._last_activity_at = time.monotonic()
                return slot

            self._state = Ce3xEngineState.STARTING
            self._workers = []
            try:
                spawned = [self._spawn_single_worker() for _ in range(self.max_workers)]
            except Exception:
                self._state = Ce3xEngineState.STOPPED
                raise

            self._workers = spawned
            self._worker_rr_idx = 0
            self._state = Ce3xEngineState.RUNNING
            self._start_count += 1
            self._last_activity_at = time.monotonic()
            slot = self._workers[0]
            self._worker_rr_idx = 1
            return slot

    def _shutdown_engine_locked(self) -> None:
        if self._state == Ce3xEngineState.STOPPED and not self._workers:
            return
        self._state = Ce3xEngineState.STOPPING
        workers_to_stop = list(self._workers)
        self._workers = []
        for w in workers_to_stop:
            w.shutdown()
        self._state = Ce3xEngineState.STOPPED
        self._shutdown_count += 1

    def _dispatcher_loop(self) -> None:
        while not self._closed:
            try:
                item = self._buffer.get(timeout=0.2)
            except queue.Empty:
                continue

            if item is None:
                self._buffer.task_done()
                break

            with self._lifecycle_lock:
                self._in_flight += 1
                self._last_activity_at = time.monotonic()

            try:
                worker = self._ensure_engine_started()
                result = worker.send_request(item)
                with self._lifecycle_lock:
                    self._total_requests_served += 1
                    self._last_activity_at = time.monotonic()
                if not item.future.done():
                    item.future.set_result(result)
            except Exception as exc:
                if not item.future.done():
                    item.future.set_exception(exc)
            finally:
                with self._lifecycle_lock:
                    self._in_flight = max(0, self._in_flight - 1)
                    self._last_activity_at = time.monotonic()
                self._buffer.task_done()

    def _watchdog_loop(self) -> None:
        while not self._closed:
            time.sleep(self._watchdog_poll_s)
            with self._lifecycle_lock:
                if self._state != Ce3xEngineState.RUNNING:
                    continue
                if self._in_flight > 0 or not self._buffer.empty():
                    continue
                idle_elapsed = time.monotonic() - self._last_activity_at
                if idle_elapsed >= self.idle_timeout_s:
                    self._shutdown_engine_locked()

    def submit(
        self,
        payload_or_cex_path: Ce3xNormalizedPayload | str | Path,
        *,
        engine_mode: Literal["auto", "synthetic_cte", "wine_cli"] = "auto",
        output_dir: Optional[str | Path] = None,
    ) -> Future[Ce3xCalculationResult]:
        """Encola una solicitud de cálculo en el búfer FIFO y devuelve un Future."""
        if self._closed:
            raise RuntimeError("Ce3xEngineManager está cerrado.")

        payload_dict: Optional[dict[str, Any]] = None
        cex_path_str: Optional[str] = None
        if isinstance(payload_or_cex_path, Ce3xNormalizedPayload):
            payload_dict = payload_or_cex_path.model_dump(mode="json")
        else:
            cex_path_str = str(payload_or_cex_path)

        fut: Future[Ce3xCalculationResult] = Future()
        req = _QueuedRequest(
            request_id=f"ce3x-{uuid4().hex[:10]}",
            payload=payload_dict,
            cex_path=cex_path_str,
            engine_mode=engine_mode,
            output_dir=str(output_dir) if output_dir else None,
            future=fut,
            enqueued_at=time.monotonic(),
        )
        try:
            self._buffer.put_nowait(req)
        except queue.Full as exc:
            raise Ce3xBufferFullError(
                f"El búfer de cálculo CE3X está lleno ({self.buffer_maxsize} solicitudes en cola). "
                "Reintenta en unos segundos."
            ) from exc

        with self._lifecycle_lock:
            self._last_activity_at = time.monotonic()
        return fut

    def calculate(
        self,
        payload_or_cex_path: Ce3xNormalizedPayload | str | Path,
        *,
        engine_mode: Literal["auto", "synthetic_cte", "wine_cli"] = "auto",
        output_dir: Optional[str | Path] = None,
        timeout_s: Optional[float] = None,
    ) -> Ce3xCalculationResult:
        """Encola la solicitud y espera síncronamente al resultado."""
        fut = self.submit(
            payload_or_cex_path,
            engine_mode=engine_mode,
            output_dir=output_dir,
        )
        effective_timeout = timeout_s if timeout_s is not None else (self.startup_timeout_s + 30.0)
        return fut.result(timeout=effective_timeout)

    def get_status(self) -> dict[str, Any]:
        """Devuelve telemetría en tiempo real del motor, el búfer y el temporizador de apagado."""
        with self._lifecycle_lock:
            alive_pids = [w.pid for w in self._workers if w.is_alive()]
            seconds_until_shutdown: Optional[float] = None
            if self._state == Ce3xEngineState.RUNNING and self._in_flight == 0 and self._buffer.empty():
                remaining = self.idle_timeout_s - (time.monotonic() - self._last_activity_at)
                seconds_until_shutdown = round(max(0.0, remaining), 2)
            return {
                "state": self._state.value,
                "active_workers": len(alive_pids),
                "max_workers": self.max_workers,
                "worker_pids": alive_pids,
                "queued_requests": self._buffer.qsize(),
                "in_flight_requests": self._in_flight,
                "buffer_maxsize": self.buffer_maxsize,
                "idle_timeout_s": self.idle_timeout_s,
                "startup_warmup_s": self.startup_warmup_s,
                "seconds_until_shutdown": seconds_until_shutdown,
                "total_requests_served": self._total_requests_served,
                "start_count": self._start_count,
                "shutdown_count": self._shutdown_count,
            }

    def close(self) -> None:
        """Detiene despachadores, watchdog y subprocesos de forma limpia."""
        if self._closed:
            return
        self._closed = True
        for _ in self._dispatcher_threads:
            try:
                self._buffer.put_nowait(None)
            except queue.Full:
                pass
        with self._lifecycle_lock:
            self._shutdown_engine_locked()


_DEFAULT_MANAGER_LOCK = threading.Lock()
_DEFAULT_MANAGER: Optional[Ce3xEngineManager] = None


def get_default_ce3x_manager() -> Ce3xEngineManager:
    """Devuelve la instancia singleton compartida del gestor bajo demanda CE3X."""
    global _DEFAULT_MANAGER
    with _DEFAULT_MANAGER_LOCK:
        if _DEFAULT_MANAGER is None or _DEFAULT_MANAGER._closed:
            _DEFAULT_MANAGER = Ce3xEngineManager()
            atexit.register(_DEFAULT_MANAGER.close)
        return _DEFAULT_MANAGER
