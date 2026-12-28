"""Small, standard-library OS primitives for private gateway data and run locks."""
from __future__ import annotations

import csv
import ctypes
import os
import re
import stat
import subprocess
import time
from functools import lru_cache
from pathlib import Path, PureWindowsPath


def is_windows() -> bool:
    return os.name == "nt"


def apply_private_umask() -> None:
    if not is_windows():
        os.umask(0o077)


def default_gateway_home() -> Path:
    return Path(os.getenv("TY_HOME") or (Path.home() / ".ty-gateway"))


# Specify pointer-width signatures, especially for handles on 64-bit Windows.
# Resolve lazily: importing the CLI must not load a Windows DLL on Unix.
_P = ctypes.c_void_p
_D = ctypes.c_uint32
_W = ctypes.c_wchar_p
_PP = ctypes.POINTER(_P)


def _winfn(library, name, result, *args):
    fn = getattr(getattr(ctypes.windll, library), name)
    fn.restype = result
    fn.argtypes = args
    return fn


def _close(handle):
    _winfn("kernel32", "CloseHandle", ctypes.c_int, _P)(handle)


def _free(pointer):
    _winfn("kernel32", "LocalFree", _P, _P)(pointer)


def _sid_text(sid):
    text = _P()
    if not _winfn("advapi32", "ConvertSidToStringSidW", ctypes.c_int, _P, _PP)(
        sid, ctypes.byref(text)
    ):
        raise PermissionError("cannot identify Windows security principal")
    try:
        return ctypes.wstring_at(text.value)
    finally:
        _free(text)


def _token_sid():
    token = _P()
    process = _winfn("kernel32", "GetCurrentProcess", _P)()
    if not _winfn("advapi32", "OpenProcessToken", ctypes.c_int, _P, _D, _PP)(
        process, 0x0008, ctypes.byref(token)  # TOKEN_QUERY
    ):
        raise PermissionError("cannot query Windows process token")
    try:
        info = _winfn("advapi32", "GetTokenInformation", ctypes.c_int,
                      _P, ctypes.c_int, _P, _D, ctypes.POINTER(_D))
        size = _D()
        info(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        if not size.value:
            raise PermissionError("cannot size Windows token information")
        buf = ctypes.create_string_buffer(size.value)
        if not info(token, 1, buf, size.value, ctypes.byref(size)):
            raise PermissionError("cannot query Windows token information")
        return _sid_text(_P.from_buffer(buf))
    finally:
        _close(token)


def _system_exe(name):
    # Do not search the working directory or PATH for an ACL utility.
    buf = ctypes.create_unicode_buffer(32768)
    count = _winfn("kernel32", "GetSystemDirectoryW", _D, _W, _D)(buf, len(buf))
    if not 0 < count < len(buf):
        raise PermissionError("cannot locate Windows system utilities")
    return str(Path(buf.value) / name)


@lru_cache(maxsize=1)
def _current_sid() -> str:
    try:
        sid = _token_sid()
    except OSError:
        result = subprocess.run([_system_exe("whoami.exe"), "/user", "/fo", "csv", "/nh"],
                                capture_output=True, check=True, timeout=10)
        # The account name can be localized, but CSV delimiters and the SID are ASCII.
        fields = next(csv.reader([result.stdout.decode("ascii", errors="replace").strip()]), [])
        sid = fields[-1] if len(fields) == 2 else ""
    if not re.fullmatch(r"S-1-(?:[0-9]+-)+[0-9]+", sid):
        raise PermissionError("invalid Windows user SID")
    return sid


def _set_private_acl(path: Path) -> None:
    try:
        subprocess.run([_system_exe("icacls.exe"), str(path.absolute()), "/inheritance:r",
                        "/grant:r", f"*{_current_sid()}:(OI)(CI)F"],
                       capture_output=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PermissionError("cannot secure gateway directory ACL") from exc


def _verify_private_acl(path: Path) -> None:
    # Do not treat an already-existing directory (including one left by a failed
    # initialization), or a file with an explicitly broadened ACL, as trusted.
    # Match the Node platform policy: current user + OS superusers (SYSTEM and
    # Administrators) only, with an explicit Allow ACE for the current user.
    owner, dacl, descriptor = _P(), _P(), _P()
    get_security = _winfn("advapi32", "GetNamedSecurityInfoW", _D,
                          _W, ctypes.c_int, _D, _PP, _PP, _PP, _PP, _PP)
    if get_security(str(path.absolute()), 1, 5, ctypes.byref(owner), None, ctypes.byref(dacl),
                    None, ctypes.byref(descriptor)):  # SE_FILE_OBJECT, OWNER | DACL
        raise PermissionError("cannot verify private Windows ACL")
    try:
        if not owner or not dacl:  # A NULL DACL grants everyone access.
            raise PermissionError("private Windows ACL required")
        user = _current_sid()
        trusted = {user, "S-1-5-18", "S-1-5-32-544"}
        if _sid_text(owner) not in trusted:
            raise PermissionError("private Windows ACL required")
        count = ctypes.c_uint16.from_address(dacl.value + 4).value  # ACL.AceCount
        if not count:
            raise PermissionError("private Windows ACL required")
        get_ace = _winfn("advapi32", "GetAce", ctypes.c_int, _P, _D, _PP)
        has_user = False
        for index in range(count):
            ace = _P()
            if not get_ace(dacl, index, ctypes.byref(ace)):
                raise PermissionError("cannot verify Windows access entry")
            # ACE_HEADER (4 bytes), ACCESS_MASK (4), then the binary SID.
            ace_type = ctypes.c_ubyte.from_address(ace.value).value
            if ace_type == 1:  # ACCESS_DENIED_ACE_TYPE never broadens access.
                continue
            if ace_type != 0:  # Only ordinary ACCESS_ALLOWED_ACE entries allowed.
                raise PermissionError("private Windows ACL required")
            principal = _sid_text(ace.value + 8)
            if principal not in trusted:
                raise PermissionError("private Windows ACL required")
            if principal == user:
                has_user = True
        if not has_user:
            raise PermissionError("private Windows ACL required")
    finally:
        _free(descriptor)


def _plain_stat(path: Path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise PermissionError("links are not private gateway data")
    return info


def _verify_private(path: Path, directory: bool) -> None:
    info = _plain_stat(path)
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise PermissionError("private directory required")
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise PermissionError("private regular file required")
    if is_windows():
        _verify_private_acl(path)
    elif info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("private owner-only permissions required")


def verify_private_dir(path: Path) -> None:
    _verify_private(path, True)


def verify_private_file(path: Path) -> None:
    _verify_private(path, False)


def ensure_private_dir(path: Path) -> None:
    try:
        path.mkdir(mode=0o777 if is_windows() else 0o700, parents=True)
    except FileExistsError:
        pass  # Never silently chmod or replace a pre-existing object.
    else:
        if is_windows():
            if not stat.S_ISDIR(_plain_stat(path).st_mode):
                raise PermissionError("private directory required")
            _set_private_acl(path)
    verify_private_dir(path)


def write_private_file_exclusive(path: Path, content: str) -> None:
    verify_private_dir(path.parent)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "w", encoding="utf-8", newline="") as handle:
        verify_private_file(path)
        handle.write(content)


def atomic_replace_file(src: Path, dst: Path, retries: int = 5) -> None:
    attempts = max(1, min(retries, 5)) if is_windows() else 1
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt + 1 == attempts:
                raise
            time.sleep(min(0.020 * 2**attempt, 0.100))


def pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if not is_windows():
        try:
            os.kill(pid, 0)
        except (ProcessLookupError, OverflowError):
            return False
        except PermissionError:
            return True
        return True
    if pid > 0xFFFFFFFF:
        return False
    last_error = _winfn("kernel32", "GetLastError", _D)
    handle = _winfn("kernel32", "OpenProcess", _P, _D, ctypes.c_int, _D)(0x1000, False, pid)
    if not handle:
        code = last_error()
        if code == 5:  # ERROR_ACCESS_DENIED: present, inaccessible.
            return True
        if code == 87:  # ERROR_INVALID_PARAMETER for a nonexistent process.
            return False
        raise OSError("cannot query Windows process")
    try:
        code = _D()
        if not _winfn("kernel32", "GetExitCodeProcess", ctypes.c_int, _P, ctypes.POINTER(_D))(
            handle, ctypes.byref(code)
        ):
            if last_error() == 5:
                return True
            raise OSError("cannot read Windows process status")
        return code.value == 259  # STILL_ACTIVE
    finally:
        _close(handle)


def is_absolute_local_path(value: str) -> bool:
    return value.startswith("/") or PureWindowsPath(value).is_absolute()
