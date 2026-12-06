"""Speech-to-text engine backed by whisper.cpp's whisper-server.

whisper-server is built with dynamically loaded ggml backends: at startup it
loads the Vulkan backend when a GPU driver is present (AMD, Intel or NVIDIA)
and the CPU variant that matches the processor's instruction set (AVX2,
AVX-512...). Dictador keeps one server running so the model stays in memory
between dictations, and falls back to a CPU-only server if the GPU one fails.
"""

import atexit
import io
import json
import logging
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import wave

import numpy as np

SAMPLE_RATE = 16000
MAX_THREADS = 8  # whisper.cpp gains little past this and starves the rest of the system

log = logging.getLogger("dictado")

# Ignore the system proxy: the server always lives on 127.0.0.1.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class EngineError(RuntimeError):
    pass


def default_threads(cpu_count=None):
    """One thread per physical core, assuming two hardware threads per core."""
    count = cpu_count or os.cpu_count() or 4
    return max(1, min(MAX_THREADS, count // 2 if count >= 4 else count))


def server_args(binary, model_path, *, port, threads, language, use_gpu, vad_model=None):
    args = [
        str(binary),
        "-m", str(model_path),
        "-t", str(threads),
        "-l", language,
        "--host", "127.0.0.1",
        "--port", str(port),
        "-nt",  # no timestamps: we only need the text
        "-sns",  # suppress non-speech tokens such as "[Música]"
    ]
    if not use_gpu:
        args.append("-ng")
    if vad_model:
        args += ["--vad", "-vm", str(vad_model)]
    return args


def detect_backend(log_text):
    """Describe the device whisper-server picked, from its startup log."""
    if "using Vulkan" not in log_text and "using CUDA" not in log_text:
        return "CPU"
    match = re.search(r"ggml_vulkan: 0 = (.+?) \(", log_text)
    return f"GPU ({match.group(1)})" if match else "GPU"


def encode_wav(audio):
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())
    return buffer.getvalue()


def _multipart(fields, filename, payload):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: audio/wav\r\n\r\n".encode()
        + payload
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _kill_with_parent(process):
    """On Windows, children outlive their parent; a kill-on-close job ties the server to Dictador."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BASIC_LIMITS(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class EXTENDED_LIMITS(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BASIC_LIMITS), ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    JobObjectExtendedLimitInformation = 9
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    limits = EXTENDED_LIMITS()
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(
        job, JobObjectExtendedLimitInformation, ctypes.byref(limits), ctypes.sizeof(limits)
    ) and kernel32.AssignProcessToJobObject(job, wintypes.HANDLE(process._handle))
    if not ok:
        log.warning("No se pudo atar whisper-server a Dictador (error %d)", ctypes.get_last_error())
    return job  # keep the handle open for Dictador's lifetime; Windows closes it on exit


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class WhisperServer:
    def __init__(self, binary, model_path, *, threads, language, use_gpu, log_path, vad_model=None):
        self.binary = binary
        self.model_path = model_path
        self.threads = threads
        self.language = language
        self.use_gpu = use_gpu
        self.vad_model = vad_model
        self.log_path = log_path
        self.process = None
        self.port = None
        self.backend = None

    def start(self, timeout=180):
        if not os.path.exists(self.binary):
            raise EngineError(f"No se encontró {self.binary}")
        if not os.path.exists(self.model_path):
            raise EngineError(f"No se encontró el modelo {self.model_path}")
        self.port = _free_port()
        args = server_args(
            self.binary, self.model_path, port=self.port, threads=self.threads,
            language=self.language, use_gpu=self.use_gpu, vad_model=self.vad_model,
        )
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        with open(self.log_path, "wb") as server_log:
            self.process = subprocess.Popen(
                args, stdout=server_log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                cwd=os.path.dirname(os.path.abspath(self.binary)), creationflags=flags,
            )
        self._job = _kill_with_parent(self.process)
        atexit.register(self.stop)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise EngineError(f"whisper-server terminó con código {self.process.returncode} (ver {self.log_path})")
            if self._healthy():
                self.backend = detect_backend(self._read_log())
                return self
            time.sleep(0.1)
        self.stop()
        raise EngineError("whisper-server no respondió a tiempo")

    def _healthy(self):
        try:
            with _OPENER.open(f"http://127.0.0.1:{self.port}/health", timeout=1) as response:
                return response.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def _read_log(self):
        try:
            with open(self.log_path, encoding="utf-8", errors="replace") as server_log:
                return server_log.read()
        except OSError:
            return ""

    def transcribe(self, audio):
        body, content_type = _multipart(
            {"response_format": "json", "temperature": "0.0"}, "audio.wav", encode_wav(audio)
        )
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/inference", data=body, headers={"Content-Type": content_type}
        )
        with _OPENER.open(request, timeout=300) as response:
            return json.loads(response.read().decode("utf-8")).get("text", "")

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


def start_engine(device, make_server):
    """Start the fastest working server for the requested device ("auto", "gpu" or "cpu")."""
    attempts = {"auto": [True, False], "gpu": [True], "cpu": [False]}[device]
    error = None
    for use_gpu in attempts:
        try:
            server = make_server(use_gpu).start()
        except EngineError as exc:
            log.warning("No arrancó el motor (%s): %s", "GPU" if use_gpu else "CPU", exc)
            error = exc
            continue
        if device == "gpu" and server.backend == "CPU":
            log.warning("Se pidió GPU pero no se encontró ninguna compatible con Vulkan; usando CPU")
        return server
    raise error
