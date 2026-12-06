# Changelog

All notable changes to Dictador are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/):

- **MAJOR**: changes that need a reinstall or break existing setups (engine, install layout, config meaning).
- **MINOR**: new features that keep existing installs and `config.json` working.
- **PATCH**: bug fixes only.

The version lives in `version.py`. A release is a `vX.Y.Z` git tag; pushing it builds the Windows transcription engine and publishes the GitHub release the installer downloads.

## [2.0.0] - 2026-12-06

### Changed

- Transcription engine moved from faster-whisper (CPU only) to whisper.cpp's `whisper-server`. It picks the hardware automatically:
  - **GPU through Vulkan** on any vendor (AMD, Intel or NVIDIA) when a driver is present, the same approach voxtype uses on Linux.
  - **CPU** otherwise, with the build variant that matches the processor (AVX2, AVX-512...).
- Greedy decoding (beam size 1) instead of beam search 3, and one thread per physical core (up to 8) instead of the engine default.
- The model stays loaded in a local `whisper-server` process between dictations.
- Models are whisper.cpp `ggml-*.bin` files stored in `%LOCALAPPDATA%\Dictador\models`; Dictador 1.x models in `~\.cache\huggingface` are no longer used.
- The installer installs the latest GitHub release (or `DICTADOR_VERSION`) instead of the `main` branch, and recreates the Python environment on each install.

### Added

- `config.json` options `device` (`auto`, `gpu`, `cpu`; default `auto`) and `threads` (default: automatic).
- The tray tooltip shows the device in use (for example `GPU (AMD Radeon Graphics)`); `dictado.log` also records the version.
- `whisper-server` is tied to Dictador: it closes with the app, even after a crash.
- Silero voice activity detection inside whisper.cpp, so silence is not transcribed.
- `whisper-server.log` with the engine's own output, for troubleshooting.
- GitHub Actions release workflow that builds `whisper-server` for Windows x64 with Vulkan and a static MSVC runtime (no Visual C++ redistributable needed).
- README banner (`assets/banner.svg`).

### Removed

- faster-whisper dependency.

## [1.0.0] - 2026-10-22

### Added

- Push-to-talk dictation with `Ctrl+Alt+Space`; the transcript is pasted without pressing Enter and the clipboard is restored.
- faster-whisper on CPU (int8, beam size 3, Spanish, VAD filter).
- Tray icon with loading/idle/recording/paused states, Pause/Resume and Exit.
- `config.json` with the Whisper model (`base`, `small`, `medium`, `large-v3-turbo`).
- One-line PowerShell installer and uninstaller with autostart.

[2.0.0]: https://github.com/J4x0-o2/dictador/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/J4x0-o2/dictador/releases/tag/v1.0.0
