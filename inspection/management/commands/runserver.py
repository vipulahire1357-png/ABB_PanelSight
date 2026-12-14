"""Run Django locally with its persistent PanelSight worker as a child process."""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import threading
import time

from django.conf import settings
from django.contrib.staticfiles.management.commands.runserver import Command as StaticRunserver
from django.core.management.base import CommandError


class _WindowsJob:
    """Tie the worker lifetime to this server process on Windows."""

    def __init__(self):
        from ctypes import wintypes

        class BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
            )]

        class ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimit),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self._kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self._kernel.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
        ]
        self._kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self._kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        info = ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if not self._kernel.SetInformationJobObject(
            self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)
        ):
            self.close()
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")

    def assign(self, process: subprocess.Popen) -> None:
        if not self._kernel.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")

    def close(self) -> None:
        if getattr(self, "handle", None):
            self._kernel.CloseHandle(self.handle)
            self.handle = None


class Command(StaticRunserver):
    """Start the worker only alongside a local serving process."""

    def inner_run(self, *args, **options):
        start_worker = settings.DEBUG and (
            not options.get("use_reloader", True) or os.environ.get("RUN_MAIN") == "true"
        )
        if not start_worker:
            return super().inner_run(*args, **options)

        if not options.get("skip_checks"):
            self.check(display_num_errors=True)
        options = {**options, "skip_checks": True}

        job = _WindowsJob() if os.name == "nt" else None
        popen_options = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            if os.name == "nt" else {"start_new_session": True}
        )
        worker = subprocess.Popen(
            [sys.executable, "manage.py", "run_panelsight_worker"],
            cwd=settings.BASE_DIR,
            env=os.environ.copy(),
            **popen_options,
        )
        stop_monitor = threading.Event()
        monitor = threading.Thread(
            target=self._monitor_worker, args=(worker, stop_monitor),
            name="panelsight-worker-monitor", daemon=False,
        )
        try:
            if job:
                job.assign(worker)
            time.sleep(0.4)
            if worker.poll() is not None:
                raise CommandError(
                    f"PanelSight worker exited during startup (exit code {worker.returncode}). "
                    "Check the worker output above."
                )
            monitor.start()
            self.stdout.write("PanelSight web server and persistent worker are starting.")
            return super().inner_run(*args, **options)
        finally:
            stop_monitor.set()
            if monitor.is_alive():
                monitor.join(timeout=2)
            self._stop_worker(worker)
            if job:
                job.close()

    def _monitor_worker(self, worker, stop_event):
        while not stop_event.wait(0.5):
            code = worker.poll()
            if code is not None:
                self.stderr.write(self.style.ERROR(
                    f"PanelSight worker exited unexpectedly (exit code {code}); queued work remains saved. "
                    "Restart runserver to recover it."
                ))
                return

    @staticmethod
    def _stop_worker(worker):
        if worker.poll() is not None:
            return
        try:
            if os.name == "nt":
                worker.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                worker.terminate()
            worker.wait(timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            worker.terminate()
            try:
                worker.wait(timeout=3)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
