import io
import wave

import numpy as np
import pytest

import engine


def test_default_threads_uses_one_per_physical_core():
    assert engine.default_threads(16) == 8
    assert engine.default_threads(8) == 4


def test_default_threads_is_capped_and_never_zero():
    assert engine.default_threads(64) == 8
    assert engine.default_threads(2) == 2
    assert engine.default_threads(1) == 1
    assert engine.default_threads(None) >= 1


def test_server_args_use_greedy_decoding_language_and_threads():
    args = engine.server_args("whisper-server", "ggml-small.bin", port=5000, threads=8, language="es", use_gpu=True)
    assert args[0] == "whisper-server"
    assert args[args.index("-m") + 1] == "ggml-small.bin"
    assert args[args.index("-t") + 1] == "8"
    assert args[args.index("-l") + 1] == "es"
    assert args[args.index("--port") + 1] == "5000"
    assert args[args.index("--host") + 1] == "127.0.0.1"
    assert "-bs" not in args  # no beam search: greedy is the fastest decoder
    assert "-ng" not in args


def test_server_args_disable_gpu_for_cpu_mode():
    args = engine.server_args("s", "m", port=1, threads=1, language="es", use_gpu=False)
    assert "-ng" in args


def test_server_args_enable_vad_only_when_model_given():
    assert "--vad" not in engine.server_args("s", "m", port=1, threads=1, language="es", use_gpu=True)
    args = engine.server_args("s", "m", port=1, threads=1, language="es", use_gpu=True, vad_model="vad.bin")
    assert "--vad" in args
    assert args[args.index("-vm") + 1] == "vad.bin"


@pytest.mark.parametrize(
    "log, expected",
    [
        ("ggml_vulkan: 0 = AMD Radeon Graphics (RADV RENOIR) | uma: 1\n"
         "whisper_backend_init_gpu: using Vulkan0 backend\n", "GPU (AMD Radeon Graphics)"),
        ("ggml_vulkan: 0 = NVIDIA GeForce RTX 3060 (NVIDIA) | uma: 0\n"
         "whisper_backend_init_gpu: using Vulkan0 backend\n", "GPU (NVIDIA GeForce RTX 3060)"),
        ("whisper_backend_init_gpu: no GPU found\n", "CPU"),
        ("", "CPU"),
    ],
)
def test_detect_backend_from_server_log(log, expected):
    assert engine.detect_backend(log) == expected


def test_encode_wav_is_16khz_mono_16bit():
    audio = np.array([0.0, 0.5, -0.5, 1.5], dtype=np.float32)
    with wave.open(io.BytesIO(engine.encode_wav(audio))) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
        samples = np.frombuffer(wav.readframes(4), dtype=np.int16)
    assert samples.tolist() == [0, 16383, -16383, 32767]  # out-of-range input is clipped


class FakeServer:
    def __init__(self, use_gpu, fail=False, backend="CPU"):
        self.use_gpu, self.fail, self.backend = use_gpu, fail, backend

    def start(self):
        if self.fail:
            raise engine.EngineError("crashed")
        return self


def make_factory(outcomes):
    calls = []

    def factory(use_gpu):
        calls.append(use_gpu)
        fail, backend = outcomes[use_gpu]
        return FakeServer(use_gpu, fail, backend)

    return factory, calls


def test_auto_tries_gpu_first():
    factory, calls = make_factory({True: (False, "GPU (X)")})
    server = engine.start_engine("auto", factory)
    assert calls == [True]
    assert server.backend == "GPU (X)"


def test_auto_falls_back_to_cpu_when_gpu_start_fails():
    factory, calls = make_factory({True: (True, None), False: (False, "CPU")})
    server = engine.start_engine("auto", factory)
    assert calls == [True, False]
    assert server.use_gpu is False


def test_cpu_mode_never_tries_gpu():
    factory, calls = make_factory({False: (False, "CPU")})
    engine.start_engine("cpu", factory)
    assert calls == [False]


def test_gpu_mode_does_not_fall_back():
    factory, calls = make_factory({True: (True, None)})
    with pytest.raises(engine.EngineError):
        engine.start_engine("gpu", factory)
    assert calls == [True]


def test_transcribe_talks_to_loopback_even_with_a_system_proxy(monkeypatch):
    import http.server
    import threading

    received = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            received["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            payload = b'{"text": " Hola mundo"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")  # nothing listens there
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    server = engine.WhisperServer("s", "m", threads=1, language="es", use_gpu=False, log_path="x")
    server.port = httpd.server_address[1]
    try:
        assert server.transcribe(np.zeros(1600, dtype=np.float32)) == " Hola mundo"
    finally:
        httpd.shutdown()
    assert b'name="response_format"\r\n\r\njson' in received["body"]
    assert b'filename="audio.wav"' in received["body"]
