"""Persistent, user-local development signing key."""
import ctypes
import os
import secrets
import stat
import tempfile
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def _windows_dpapi(data, *, decrypt=False):
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source, output = Blob(len(data), buffer), Blob()
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel.LocalFree(ctypes.cast(output.data, ctypes.c_void_p))


def development_secret(directory: Path) -> str:
    """Create once, using Windows user-scoped DPAPI or a private POSIX file."""
    path = directory / ".panelsight-dev-secret"
    windows = os.name == "nt"
    try:
        if not path.exists():
            value = secrets.token_urlsafe(64).encode("ascii")
            payload = b"dpapi-v1:" + _windows_dpapi(value) if windows else b"private-v1:" + value
            fd, temporary = tempfile.mkstemp(prefix=".panelsight-dev-secret.", dir=directory)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    # Publish the complete file without replacing a concurrent creator's key.
                    os.link(temporary, path)
                except FileExistsError:
                    pass
            finally:
                os.unlink(temporary)
        if path.is_symlink() or not path.is_file():
            raise ValueError("Invalid secret file")
        if not windows and (stat.S_IMODE(path.stat().st_mode) & 0o077 or path.stat().st_uid != os.getuid()):
            raise ValueError("Secret file permissions are too broad")
        payload = path.read_bytes()
        prefix = b"dpapi-v1:" if windows else b"private-v1:"
        if not payload.startswith(prefix):
            raise ValueError("Invalid secret file format")
        value = _windows_dpapi(payload[len(prefix):], decrypt=True) if windows else payload[len(prefix):]
        secret = value.decode("ascii")
        if len(secret) < 50:
            raise ValueError("Invalid secret length")
        return secret
    except (OSError, ValueError, UnicodeError) as exc:
        raise ImproperlyConfigured(
            "Cannot securely load the development Django secret. Configure PANELSIGHT_DJANGO_SECRET "
            "or check access to .panelsight-dev-secret."
        ) from exc
