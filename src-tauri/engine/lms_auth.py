"""Wiseman LMS authentication and Windows DPAPI helpers.

The engine binds these functions to its existing runtime namespace for compatibility.
"""
import sys
import base64
import re

def _protect_secret(secret: str) -> str:
    """Protect a credential with Windows DPAPI for the current Windows user."""
    if not secret:
        return ""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]
        raw = secret.encode("utf-8")
        buf = ctypes.create_string_buffer(raw)
        in_blob = DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
        out_blob = DATA_BLOB()
        if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(in_blob), "WisemanLogin", None, None, None, 0, ctypes.byref(out_blob)):
            return ""
        try:
            protected = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return base64.b64encode(protected).decode("ascii")
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return ""


def _unprotect_secret(value: str) -> str:
    if not value or sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]
        raw = base64.b64decode(value)
        buf = ctypes.create_string_buffer(raw)
        in_blob = DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
        out_blob = DATA_BLOB()
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
            return ""
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData).decode("utf-8")
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return ""


def try_login_with_saved_credentials(page, state: dict, memory: dict, kinematics) -> bool:
    """Fill Wiseman login only when the user opted in during first-launch setup."""
    username = str(memory.get("wiseman_login_name", "")).strip()
    password = _unprotect_secret(str(memory.get("wiseman_password_dpapi", "")))
    if not username or not password:
        return False
    try:
        user = page.locator('input[type="email"], input[name*="user" i], input[id*="user" i], input[name*="login" i], input[type="text"]').first
        pwd = page.locator('input[type="password"]').first
        if user.count() == 0 or pwd.count() == 0:
            return False
        user.fill(username)
        pwd.fill(password)
        submit = page.locator('button[type="submit"], input[type="submit"], button').filter(has_text=re.compile(r"login|sign in", re.I)).first
        if submit.count() > 0:
            submit.click(timeout=5000)
        else:
            pwd.press("Enter")
        print("[Login] Saved Wiseman credentials submitted securely.")
        return True
    except Exception as exc:
        print(f"[Login] Automatic login could not be completed: {exc}")
        return False

