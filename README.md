<p align="center"><img src="assets/banner.svg" alt="Dictador" width="100%"></p>

# Dictador

Dictado por voz local para Windows. Presioná un atajo, hablá, y el texto aparece en la aplicación donde estés. Todo corre en tu PC con [whisper.cpp](https://github.com/ggml-org/whisper.cpp): el audio nunca sale de tu máquina.

## Instalación

Abrí PowerShell y ejecutá:

```powershell
irm https://raw.githubusercontent.com/J4x0-o2/dictador/main/install.ps1 | iex
```

El instalador te pregunta qué modelo usar (por defecto `small`), instala Python y las dependencias de forma aislada con [uv](https://github.com/astral-sh/uv), descarga el motor y el modelo, y configura el inicio automático con Windows.

Para instalar una versión concreta: `$env:DICTADOR_VERSION = "2.0.0"` antes del comando.

## Uso

| Acción | Cómo |
| --- | --- |
| Empezar / terminar de dictar | `Ctrl+Alt+Espacio` |
| Pausar / reanudar | Clic derecho en el ícono de la bandeja |
| Salir | Clic derecho → Salir |

El texto se pega con `Ctrl+V` **sin presionar Enter**, para que puedas revisarlo antes de enviarlo.

Colores del ícono: naranja = cargando, azul = listo, rojo = grabando, gris = en pausa. Al pasar el mouse sobre el ícono ves qué dispositivo está usando.

## Hardware: se optimiza solo

Al arrancar, Dictador elige el hardware más rápido disponible, sin que tengas que configurar nada:

| Tu equipo | Qué usa |
| --- | --- |
| GPU AMD, Intel o NVIDIA con drivers al día | GPU mediante Vulkan |
| Sin GPU compatible | CPU, con la variante optimizada para tu procesador (AVX2, AVX-512...) y un hilo por núcleo físico |

Si la GPU falla al arrancar, vuelve a intentar con la CPU. El dispositivo elegido queda en `dictado.log`.

## Configuración

Todo queda en `%LOCALAPPDATA%\Dictador`:

- `config.json`:
  - `model`: modelo de Whisper (`base`, `small`, `medium`, `large-v3-turbo`). El archivo `models\ggml-<modelo>.bin` tiene que existir; el instalador lo descarga.
  - `device`: `auto` (por defecto), `gpu` o `cpu` para forzar uno.
  - `threads`: hilos de CPU; si no está, se calcula solo.

  Reiniciá Dictador después de cambiarlo. Ejemplo:

  ```json
  { "model": "small", "device": "auto" }
  ```

- `dictado.log`: registro de cada grabación, transcripción y del dispositivo usado.
- `whisper-server.log`: salida del motor, útil si algo falla.

## Estado de la versión 2.0.0

Probado en Linux (Ryzen 7 5825U con Radeon integrada, modelo `small`, 11 s de audio):

| Motor | Tiempo de transcripción |
| --- | --- |
| Dictador 1.x (faster-whisper, CPU) | 2.9 s |
| 2.0.0 con GPU (Vulkan) | 0.81 s |
| 2.0.0 con CPU | 2.35 s |

### Pendiente de verificar

- Compilación del motor para Windows en GitHub Actions (`release.yml`).
- Instalación y desinstalación en Windows con el instalador nuevo.
- Uso real en Windows: ícono de la bandeja mostrando `GPU (...)` o `CPU`, atajo, pegado y velocidad.
- Los tests que solo corren en Windows (`test_tray.py`).

### Limitaciones conocidas

- Si `whisper-server` se cierra a mitad de la sesión, no se reinicia solo: hay que reiniciar Dictador.
- Si la GPU falla y Dictador cae a CPU, `whisper-server.log` se sobrescribe y se pierde el detalle del error de la GPU.
- Una GPU por software (por ejemplo, el controlador básico de Microsoft) puede detectarse como GPU y ser más lenta que la CPU; en ese caso poné `"device": "cpu"`.
- El instalador borra el entorno de Python antes de reinstalarlo: si se corta a mitad de camino, volvé a ejecutarlo.
- El arranque real del servidor (`WhisperServer.start`) no tiene tests automáticos; se verificó a mano.

## Desinstalación

```powershell
irm https://raw.githubusercontent.com/J4x0-o2/dictador/main/uninstall.ps1 | iex
```

## Versiones

Dictador usa [versionado semántico](https://semver.org/lang/es/) (`MAYOR.MENOR.PARCHE`). Qué cambió en cada versión y cómo se versiona: [CHANGELOG.md](CHANGELOG.md).

## Desarrollo

```powershell
uv venv --python 3.11
uv pip install -r requirements.txt pytest
.venv\Scripts\python -m pytest
```

Para correr la app hacen falta el motor en `bin\` y un modelo en `models\` (descargalos de la última release y de [Hugging Face](https://huggingface.co/ggerganov/whisper.cpp)), y después `.venv\Scripts\python dictado.py`.

Publicar una versión: actualizá `version.py` y `CHANGELOG.md`, y subí el tag `vX.Y.Z`. El workflow `release.yml` compila `whisper-server` con Vulkan para Windows y crea la release.
