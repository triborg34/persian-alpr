"""System health for the dashboard: CPU, RAM, disk, thermals, GPU, process load.

Uses psutil (pure python, no root needed). GPU data is best-effort via
`nvidia-smi` and is simply omitted when there is no NVIDIA device.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import Any, Dict, List

try:
    import psutil
except ImportError:  # keep the app importable without psutil
    psutil = None  # type: ignore

START_TS = time.time()

_PROC = None
if psutil is not None:
    try:
        _PROC = psutil.Process()
        _PROC.cpu_percent(interval=None)  # prime the per-process counter
    except Exception:
        _PROC = None

_PREV: Dict[str, Any] = {"ts": 0.0, "total": None, "percpu": None, "cpu": 0.0, "cores": []}


def _busy_ratio(t) -> tuple[float, float]:
    """(busy seconds, total seconds) from a cpu_times / scputimes tuple."""
    idle = getattr(t, "idle", 0.0)
    total = sum(
        getattr(t, f, 0.0)
        for f in ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")
    )
    return total - idle, total


def _sample_cpu() -> tuple[float, List[float]]:
    """CPU utilisation since the previous call, overall and per core."""
    if psutil is None:
        return 0.0, []
    now = time.time()
    try:
        total = psutil.cpu_times()
        per = psutil.cpu_times(percpu=True)
    except Exception:
        return _PREV["cpu"], _PREV["cores"]

    if _PREV["total"] is None:
        _PREV.update(ts=now, total=total, percpu=per)
        return 0.0, [0.0] * len(per)

    dt = now - _PREV["ts"]
    if dt < 0.05:  # too soon to be meaningful; keep the previous reading
        return _PREV["cpu"], _PREV["cores"]

    b0, t0 = _busy_ratio(_PREV["total"])
    b1, t1 = _busy_ratio(total)
    cpu = 100.0 * (b1 - b0) / max(1e-6, (t1 - t0))

    cores: List[float] = []
    for p0, p1 in zip(_PREV["percpu"] or [], per):
        cb0, ct0 = _busy_ratio(p0)
        cb1, ct1 = _busy_ratio(p1)
        cores.append(max(0.0, min(100.0, 100.0 * (cb1 - cb0) / max(1e-6, ct1 - ct0))))

    cpu = max(0.0, min(100.0, cpu))
    _PREV.update(ts=now, total=total, percpu=per, cpu=cpu, cores=cores)
    return cpu, cores
_LAST: Dict[str, Any] = {"ts": 0.0, "cpu": 0.0}


def _cpu_percent() -> float:
    return _sample_cpu()[0]


def _gpu() -> List[Dict[str, Any]]:
    if not shutil.which("nvidia-smi"):
        return []
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2,
        )
        rows = []
        for line in out.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 5:
                rows.append(
                    {
                        "name": parts[0],
                        "util": float(parts[1] or 0),
                        "mem_used_mb": float(parts[2] or 0),
                        "mem_total_mb": float(parts[3] or 0),
                        "temp_c": float(parts[4] or 0),
                    }
                )
        return rows
    except Exception:
        return []


def _temps() -> List[Dict[str, Any]]:
    if psutil is None or not hasattr(psutil, "sensors_temperatures"):
        return []
    out: List[Dict[str, Any]] = []
    try:
        for chip, entries in (psutil.sensors_temperatures() or {}).items():
            for e in entries[:3]:
                if e.current is not None:
                    out.append({"chip": chip, "label": e.label or chip, "c": round(e.current, 1)})
    except Exception:
        return []
    return out[:6]


def _grabber_threads() -> Dict[str, Any]:
    """Camera/worker thread count without importing the manager (avoids a cycle)."""
    if psutil is None:
        return {"threads": 0}
    try:
        return {"threads": psutil.Process().num_threads()}
    except Exception:
        return {"threads": 0}


def snapshot(data_dir: str | None = None) -> Dict[str, Any]:
    """One system health payload for the dashboard."""
    data_dir = data_dir or os.getcwd()
    if psutil is None:
        return {"available": False}

    now = time.time()
    cpu_now, cpu_cores = _sample_cpu()
    _LAST["ts"] = now
    _LAST["cpu"] = cpu_now

    vm = psutil.virtual_memory()
    sw = psutil.swap_memory()
    try:
        disk = psutil.disk_usage(data_dir)
    except Exception:
        disk = psutil.disk_usage("/")
    load1, load5, load15 = (psutil.getloadavg() if hasattr(psutil, "getloadavg") else (0, 0, 0))
    proc = _PROC or psutil.Process()
    with_mem = getattr(proc, "memory_info", None)
    try:
        proc_cpu = round(proc.cpu_percent(interval=None), 1)
    except Exception:
        proc_cpu = 0.0

    cores = cpu_cores

    return {
        "available": True,
        "ts": int(now),
        "uptime_s": int(now - START_TS),
        "cpu": {
            "percent": round(_LAST["cpu"], 1),
            "cores": cores[:16],
            "count": psutil.cpu_count(logical=True),
            "physical": psutil.cpu_count(logical=False),
            "load": [round(load1, 2), round(load5, 2), round(load15, 2)],
            "freq_mhz": round(getattr(psutil.cpu_freq(), "current", 0) or 0),
        },
        "memory": {
            "total_gb": round(vm.total / 1e9, 1),
            "used_gb": round(vm.used / 1e9, 1),
            "percent": round(vm.percent, 1),
        },
        "swap": {"total_gb": round(sw.total / 1e9, 1), "percent": round(sw.percent, 1)},
        "disk": {
            "path": data_dir,
            "total_gb": round(disk.total / 1e9, 1),
            "used_gb": round(disk.used / 1e9, 1),
            "percent": round(disk.percent, 1),
        },
        "process": {
            "pid": proc.pid,
            "rss_mb": round((with_mem().rss if with_mem else 0) / 1e6, 1),
            "cpu_percent": proc_cpu,
            "threads": proc.num_threads(),
        },
        "temps": _temps(),
        "gpu": _gpu(),
    }
