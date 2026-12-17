"""User-scoped Windows DPAPI. Never fall back to saving cleartext."""
import base64
import ctypes as c
from ctypes import wintypes as w


class Blob(c.Structure):
    _fields_ = [("size", w.DWORD), ("data", c.c_void_p)]


def transform(data: bytes, decrypt: bool) -> bytes:
    source = c.create_string_buffer(data)
    incoming = Blob(len(data), c.addressof(source))
    result = Blob()
    crypt = c.WinDLL("crypt32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not operation(c.byref(incoming), None, None, None, None, 1, c.byref(result)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(result.data, result.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(result.data))


def protect(value: str) -> str:
    return base64.b64encode(transform(value.encode(), False)).decode("ascii")


def reveal(value: str) -> str:
    return transform(base64.b64decode(value, validate=True), True).decode()
