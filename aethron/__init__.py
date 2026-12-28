"""AETHRON, a personal AI assistant for the desktop."""
import os
import sys

__version__ = "2.3.1"
APP = "AETHRON"


def _certificates():
    """Python from python.org comes to the Mac without the list of trusted certificates, so every secure connection of aiohttp would fail.
    Then the list of the package certifi is used. It has to happen before anything opens a connection."""
    import ssl
    p = ssl.get_default_verify_paths()
    if p.cafile or p.capath and os.listdir(p.capath) or os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    except ImportError:
        pass


if sys.platform != "win32":
    _certificates()
