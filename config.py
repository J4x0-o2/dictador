import json
import logging

DEVICES = ("auto", "gpu", "cpu")
DEFAULTS = {"model": "small", "device": "auto", "threads": None}

log = logging.getLogger("dictado")


def load_config(path):
    """Read user settings from a JSON file, falling back to defaults on any problem."""
    try:
        # utf-8-sig tolerates the BOM that Windows PowerShell 5.1 adds
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return dict(DEFAULTS)
    except (OSError, ValueError):
        log.warning("config.json inválido, usando valores por defecto")
        return dict(DEFAULTS)
    if not isinstance(data, dict):
        return dict(DEFAULTS)
    config = {**DEFAULTS, **data}
    if config["device"] not in DEVICES:
        log.warning("device '%s' inválido, usando 'auto'", config["device"])
        config["device"] = "auto"
    threads = config["threads"]
    if threads is not None and (not isinstance(threads, int) or isinstance(threads, bool) or threads < 1):
        log.warning("threads '%s' inválido, se calcula automáticamente", threads)
        config["threads"] = None
    return config
