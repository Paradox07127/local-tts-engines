"""What the engine and the frontend tests share: the base models and a free port."""
from pathlib import Path
import socket
import sys

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / 'voice'))
import models  # noqa: E402

MANIFEST = models.GSV


def base_dir():
    """Where voice/models.py looks for the base models: GSV_BASE_DIR, else this checkout's own."""
    return models.GSV_DIR


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]
