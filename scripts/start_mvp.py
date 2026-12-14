"""Start local Nexus; own only a local model process started by this launcher."""

import contextlib
import ctypes
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import urlopen


def reachable(url, timeout=0.35):
    try:
        with urlopen(url, timeout=timeout) as response:
            return response.status == 200
    except OSError:
        return False


def occupied(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.35):
            return True
    except OSError:
        return False


@contextlib.contextmanager
def windows_job():
    """Windows closes only our children on terminal close, not existing services."""
    if os.name != "nt":
        yield lambda _proc: True
        return
    from ctypes import wintypes

    class Limits(ctypes.Structure):
        _fields_ = [("job_time", ctypes.c_int64), ("process_time", ctypes.c_int64),
                    ("flags", wintypes.DWORD), ("min_ws", ctypes.c_size_t),
                    ("max_ws", ctypes.c_size_t), ("active", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("schedule", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Limits), ("io", ctypes.c_uint64 * 6),
                    ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                    ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    api.CreateJobObjectW.restype = wintypes.HANDLE
    api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    api.SetInformationJobObject.restype = wintypes.BOOL
    api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    api.AssignProcessToJobObject.restype = wintypes.BOOL
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.CloseHandle.restype = wintypes.BOOL

    handle = api.CreateJobObjectW(None, None)
    params = Extended()
    params.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    try:
        ready = handle and api.SetInformationJobObject(handle, 9, ctypes.byref(params), ctypes.sizeof(params))
        yield lambda proc: bool(ready and api.AssignProcessToJobObject(handle, int(proc._handle)))
    finally:
        if handle:
            api.CloseHandle(handle)


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=4)


def locate_ollama():
    executable = shutil.which("ollama")
    if executable:
        return executable
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        path = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Ollama" / "ollama.exe"
        if path.is_file():
            return str(path)
    return None


def main():
    env = os.environ.copy()
    env.update(HOST="127.0.0.1", PORT=env.get("PORT", "8080"), DEBUG="false")
    if occupied(int(env["PORT"])):
        print(f"Nexus port {env['PORT']} is already in use. Stop the old game before starting.", flush=True)
        return 1
    ollama = web = None
    try:
        with windows_job() as add_to_job:
            # Do not start another model server when an existing backend is available.
            local = env.get("AI_BACKEND", "ollama") == "ollama"
            default_url = env.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
            if (local and default_url in ("http://127.0.0.1:11434", "http://localhost:11434")
                    and not occupied(11434) and not reachable("http://127.0.0.1:1234/v1/models")):
                executable = locate_ollama()
                if executable:
                    ollama = subprocess.Popen([executable, "serve"], env={**env, "OLLAMA_HOST": "127.0.0.1:11434"},
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if not add_to_job(ollama):
                        stop(ollama)
                        ollama = None
                        print("Could not tie Ollama to this terminal. Start Ollama separately if needed.", flush=True)
                    else:
                        for _ in range(30):
                            if ollama.poll() is not None or reachable(default_url + "/api/tags"):
                                break
                            time.sleep(.15)
                        print("Started a local Ollama process for this game.", flush=True)
            web = subprocess.Popen([sys.executable, "-m", "src.server.app"], env=env)
            add_to_job(web)
            print(f"Open http://127.0.0.1:{env['PORT']}. Ctrl+C or close this window to stop.", flush=True)
            return web.wait()
    except KeyboardInterrupt:
        return 0
    finally:
        stop(web)
        stop(ollama)


if __name__ == "__main__":
    raise SystemExit(main())
