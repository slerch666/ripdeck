"""Pure-Python network share parser, Windows drive mapping (net use), and Linux/Docker CIFS snippet generator."""

from __future__ import annotations

import re
import subprocess
import sys
from typing import Optional


def parse_network_share(raw_path: str) -> tuple[str, str]:
    """Parse '\\\\server\\share\\sub', '//server/share', or 'smb://server/share' into (server, share_and_subpath)."""
    text = (raw_path or "").strip()
    if not text:
        raise ValueError("Network share path cannot be empty.")

    if text.lower().startswith("smb://"):
        text = text[6:]
    text = text.lstrip("\\/").replace("\\", "/")
    parts = [p for p in text.split("/") if p]
    if len(parts) < 2:
        raise ValueError(f"Expected server and share name (e.g. \\\\NAS\\Anime), got: {raw_path}")

    server = parts[0]
    share_path = "/".join(parts[1:])
    return server, share_path


def normalize_unc_path(raw_path: str) -> str:
    """Normalize any UNC or smb:// share path to Windows UNC format '\\\\server\\share'."""
    server, share_path = parse_network_share(raw_path)
    win_share = share_path.replace("/", "\\")
    return f"\\\\{server}\\{win_share}"


def normalize_drive_letter(drive_letter: str) -> str:
    cleaned = (drive_letter or "").strip().upper()
    if cleaned and cleaned[0].isalpha():
        return f"{cleaned[0]}:"
    raise ValueError(f"Invalid Windows drive letter: {drive_letter}")


def build_windows_net_use_cmd(
    drive_letter: str,
    unc_path: str,
    username: str = "",
    password: str = "",
    persistent: bool = True,
) -> list[str]:
    """Build a Windows 'net use' command to map a drive letter to a UNC share."""
    drv = normalize_drive_letter(drive_letter)
    unc = normalize_unc_path(unc_path)
    cmd = ["net", "use", drv, unc]
    if password:
        cmd.append(password)
    if username and username.strip():
        cmd.append(f"/user:{username.strip()}")
    cmd.append(f"/persistent:{'yes' if persistent else 'no'}")
    return cmd


def _map_windows_drive_win32(
    drive_letter: str,
    unc_path: str,
    username: str = "",
    password: str = "",
    persistent: bool = True,
) -> tuple[bool, str]:
    """Map a Windows network drive via Win32 WNetAddConnection2W (keeps passwords off CLI)."""
    import ctypes
    from ctypes import wintypes

    class NETRESOURCEW(ctypes.Structure):
        _fields_ = [
            ("dwScope", wintypes.DWORD),
            ("dwType", wintypes.DWORD),
            ("dwDisplayType", wintypes.DWORD),
            ("dwUsage", wintypes.DWORD),
            ("lpLocalName", wintypes.LPWSTR),
            ("lpRemoteName", wintypes.LPWSTR),
            ("lpComment", wintypes.LPWSTR),
            ("lpProvider", wintypes.LPWSTR),
        ]

    RESOURCETYPE_DISK = 0x00000001
    CONNECT_UPDATE_PROFILE = 0x00000001

    nr = NETRESOURCEW()
    nr.dwType = RESOURCETYPE_DISK
    nr.lpLocalName = drive_letter
    nr.lpRemoteName = unc_path

    mpr = ctypes.WinDLL("mpr")
    mpr.WNetAddConnection2W.argtypes = [
        ctypes.POINTER(NETRESOURCEW),
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
    ]
    mpr.WNetAddConnection2W.restype = wintypes.DWORD

    user_arg = username.strip() if (username and username.strip()) else None
    pass_arg = password if password else None
    flags = CONNECT_UPDATE_PROFILE if persistent else 0
    rc = int(mpr.WNetAddConnection2W(ctypes.byref(nr), pass_arg, user_arg, flags))
    if rc == 0:
        return True, f"Mapped {drive_letter} -> {unc_path}"
    try:
        err_msg = ctypes.FormatError(rc).strip()
    except Exception:
        err_msg = f"Win32 error {rc}"
    return False, f"Failed to map {drive_letter} ({rc}): {err_msg}"


def map_windows_drive(
    drive_letter: str,
    unc_path: str,
    username: str = "",
    password: str = "",
    persistent: bool = True,
) -> tuple[bool, str]:
    """Map a Windows network drive using Win32 WNetAddConnection2W (never logs or passes passwords on CLI)."""
    if sys.platform != "win32":
        return False, "Windows drive mapping is only supported on Windows."

    try:
        drv = normalize_drive_letter(drive_letter)
        unc = normalize_unc_path(unc_path)
    except ValueError as exc:
        return False, str(exc)

    try:
        return _map_windows_drive_win32(
            drive_letter=drv,
            unc_path=unc,
            username=username,
            password=password,
            persistent=persistent,
        )
    except Exception:
        # Fallback to 'net use' only if mpr.dll is unavailable
        cmd = build_windows_net_use_cmd(
            drive_letter=drv,
            unc_path=unc,
            username=username,
            password=password,
            persistent=persistent,
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode == 0, output.strip() or f"Exited with code {proc.returncode}"


def generate_linux_mount_snippets(
    raw_path: str,
    username: str = "user",
    mount_point: str = "/mnt/anime",
    uid: int = 1000,
    gid: int = 1000,
) -> dict[str, str]:
    """Generate copy-paste Linux mount, /etc/fstab, and Docker Compose CIFS volume snippets."""
    server, share_path = parse_network_share(raw_path)
    cifs_source = f"//{server}/{share_path}"
    clean_user = (username or "user").strip()
    clean_mount = (mount_point or "/mnt/anime").strip() or "/mnt/anime"
    vol_name = re.sub(r"[^a-z0-9_]", "_", PathLikeSanitize(clean_mount)).strip("_") or "media_share"

    mount_cmd = (
        f"sudo mkdir -p {clean_mount} && "
        f"sudo mount -t cifs '{cifs_source}' '{clean_mount}' "
        f"-o username={clean_user},vers=3.0,uid={uid},gid={gid},file_mode=0664,dir_mode=0775,iocharset=utf8"
    )

    fstab_line = (
        f"{cifs_source}  {clean_mount}  cifs  "
        f"credentials=/root/.smbcredentials,vers=3.0,uid={uid},gid={gid},file_mode=0664,dir_mode=0775,iocharset=utf8,_netdev  0  0"
    )

    docker_compose = (
        "volumes:\n"
        f"  {vol_name}:\n"
        "    driver: local\n"
        "    driver_opts:\n"
        "      type: cifs\n"
        f"      o: \"username={clean_user},password=YOUR_PASSWORD,vers=3.0,uid={uid},gid={gid},file_mode=0664,dir_mode=0775,iocharset=utf8\"\n"
        f"      device: \"{cifs_source}\""
    )

    return {
        "cifs_source": cifs_source,
        "mount_cmd": mount_cmd,
        "fstab": fstab_line,
        "docker_compose": docker_compose,
    }


def PathLikeSanitize(mount_point: str) -> str:
    return mount_point.rstrip("/").rsplit("/", 1)[-1].lower()
