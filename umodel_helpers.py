"""Helper for managing UModel (UE Viewer) tool.

UModel (also known as UE Viewer) is a tool by Konstantin Nosov (Gildor) for
viewing and extracting assets from Unreal Engine games.

Credit: UModel by Konstantin Nosov (Gildor) - https://www.gildor.org/en/projects/umodel

Auto-downloads to D:/blender_tools/ (Windows) or the addon tools folder to keep
it separate from the addon.
"""

from __future__ import annotations

import platform
import re
import shutil
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path


# Download to D: drive by default to keep separate from addon
DEFAULT_TOOL_DIR = Path("D:/blender_tools/umodel")

# Fallback to addon folder if D: drive not available
ADDON_ROOT = Path(__file__).resolve().parent
FALLBACK_TOOL_DIR = ADDON_ROOT / "tools" / "umodel"

# Executable name is platform-dependent
if platform.system() == "Windows":
    _EXE_NAME = "umodel.exe"
else:
    _EXE_NAME = "umodel"

# Official download page
_DOWNLOAD_PAGE = "https://www.gildor.org/en/projects/umodel"


def _local_drives():
    """Every local fixed/removable drive letter on Windows (network, CD and unknown drives skipped: a
    disconnected network drive can hang for seconds). Other systems: the filesystem root."""
    if platform.system() != "Windows":
        return [Path("/")]
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        mask = k32.GetLogicalDrives()
        out = []
        for i in range(26):
            if mask & (1 << i):
                root = f"{chr(65 + i)}:\\"
                if k32.GetDriveTypeW(ctypes.c_wchar_p(root)) in (2, 3):   # DRIVE_REMOVABLE, DRIVE_FIXED
                    out.append(Path(root))
        return out
    except Exception:
        return [Path(f"{d}:/") for d in "CDEFGH"]


def _candidate_dirs():
    """Places a hand-installed UModel lives (its zip unpacks to a 'umodel_win32' folder), on ANY user's PC:
    every local drive's root and every folder one level down (X:\\Tools\\umodel_win32, X:\\Games\\UModel...),
    plus Downloads / Desktop / Documents. Widened 2026-12-15 (Billy: not everyone uses the same drive)."""
    home = Path.home()
    names = ("umodel_win32", "umodel_win64", "umodel", "UModel", "UEViewer")
    out = [ADDON_ROOT / "tools" / "Blender-UE4-Importer"]
    for r in [home / "Downloads", home / "Desktop", home / "Documents"]:
        out += [r / n for n in names]
    drives = _local_drives()
    for d in drives:
        out += [d / n for n in names]
        try:
            subs = [p for p in d.iterdir() if p.is_dir() and not p.name.startswith(('$', 'System Volume'))]
        except OSError:
            subs = []
        for s in subs[:400]:
            out += [s / n for n in names]
    out += drives   # a loose umodel.exe at a drive root, last
    return out


_FOUND_CACHE = {"quick_t": -1e9, "dir": None, "deep": None, "deep_started": False}


def _quick_dirs():
    """Cheap places (a few dozen paths, ~1 ms): home folders + each drive's root names."""
    home = Path.home()
    names = ("umodel_win32", "umodel_win64", "umodel", "UModel", "UEViewer")
    out = [ADDON_ROOT / "tools" / "Blender-UE4-Importer"]
    for r in [home / "Downloads", home / "Desktop", home / "Documents"] + _local_drives():
        out += [r / n for n in names]
    return out


def _deep_scan_thread():
    try:
        _FOUND_CACHE["deep"] = _search_existing_install() or False
    except Exception:
        _FOUND_CACHE["deep"] = False


def find_existing_install():
    """Folder holding an existing UModel, or None. Panels call this on every redraw, so: the quick places are
    checked at most every 60 s (~1 ms); the full scan (every drive, one folder down, ~1.5 s on 6 drives) runs ONCE
    per session on a background thread and its answer is used as soon as it is ready."""
    import time
    import threading
    if _FOUND_CACHE["deep"]:
        return _FOUND_CACHE["deep"]
    now = time.monotonic()
    if now - _FOUND_CACHE["quick_t"] >= 60.0:
        _FOUND_CACHE["quick_t"] = now
        _FOUND_CACHE["dir"] = _search_existing_install(_quick_dirs())
    if _FOUND_CACHE["dir"] is None and not _FOUND_CACHE["deep_started"]:
        _FOUND_CACHE["deep_started"] = True
        threading.Thread(target=_deep_scan_thread, daemon=True, name="UModelScan").start()
    return _FOUND_CACHE["dir"]


def _search_existing_install(dirs=None):
    loose = None
    for d in (dirs if dirs is not None else _candidate_dirs()):
        try:
            if (d / _EXE_NAME).is_file():
                if platform.system() != "Windows" or (d / "SDL2.dll").is_file():
                    return d
                loose = loose or d
        except OSError:
            continue
    return loose


def get_tool_dir():
    """Get the tool directory.

    Checks (in order):
    1. Path saved in add-on preferences (survives restarts).
    2. Default location on D: drive (Windows).
    3. Fallback inside the addon's tools/ folder.
    """
    # Check preferences first
    try:
        from . import preferences as _prefs
        saved = _prefs.get_umodel_path()
        if saved:
            p = Path(saved)
            if p.is_dir():
                return p
    except Exception:
        pass

    # Added 2026-12-15 (Billy: "I could have sworn this was installed"): UModel was on his PC in D:\umodel_win32
    # (the folder its own zip unpacks to) but the add-on only looked in D:\blender_tools\umodel. When that folder
    # has no umodel.exe, use an existing copy from the usual places. Prefs and a working default are unchanged.
    try:
        if not (DEFAULT_TOOL_DIR / _EXE_NAME).exists():
            found = find_existing_install()
            if found is not None:
                return found
    except Exception:
        pass

    # Try D: drive first
    try:
        if DEFAULT_TOOL_DIR.drive and Path(DEFAULT_TOOL_DIR.drive).exists():
            DEFAULT_TOOL_DIR.parent.mkdir(parents=True, exist_ok=True)
            return DEFAULT_TOOL_DIR
    except Exception:
        pass

    # Fallback to addon folder
    FALLBACK_TOOL_DIR.parent.mkdir(parents=True, exist_ok=True)
    return FALLBACK_TOOL_DIR


def status() -> tuple[bool, str]:
    """Return (ready, message) tuple for UI display."""
    tool_dir = get_tool_dir()

    umodel_exe = tool_dir / _EXE_NAME
    if umodel_exe.exists():
        return True, f"UModel ready at {tool_dir}"

    if tool_dir.exists():
        return False, f"UModel at {tool_dir} appears incomplete (missing {_EXE_NAME})"

    return False, (f"UModel not found (also looked in the usual folders such as D:\\umodel_win32). "
                   f"Install it to {tool_dir}, or set its folder in the add-on Preferences")


def tool_path() -> str:
    """Return expected tool directory path for UI display."""
    return str(get_tool_dir())


def executable_path() -> str | None:
    """Return path to the UModel executable if it exists, None otherwise."""
    tool_dir = get_tool_dir()
    umodel_exe = tool_dir / _EXE_NAME
    return str(umodel_exe) if umodel_exe.exists() else None


def _find_download_url() -> str | None:
    """Scrape the official UModel project page to find a direct download URL.

    Parses the HTML at gildor.org/en/projects/umodel and looks for href
    attributes that point to a ZIP or EXE containing "umodel" in the name.
    Returns an absolute URL string, or None if nothing is found.

    When a scraped URL returns HTTP 404 (common for 32-bit builds after the
    site switched to 64-bit only), the function automatically tries a win64
    variant of the same path before giving up.
    """
    try:
        req = urllib.request.Request(
            _DOWNLOAD_PAGE,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="replace")

        # Look for download links: href="...umodel...zip" or ...exe
        patterns = [
            r'href=["\']([^"\']*umodel[^"\']*\.zip)["\']',
            r'href=["\']([^"\']*umodel[^"\']*\.exe)["\']',
            r'href=["\']([^"\']*ueviewer[^"\']*\.zip)["\']',
        ]
        for pat in patterns:
            for m in re.findall(pat, html, re.IGNORECASE):
                # Convert relative URLs to absolute
                url = m if m.startswith("http") else urllib.parse.urljoin(_DOWNLOAD_PAGE, m)
                if not url or url.endswith("#"):
                    continue

                # Build a list of candidates: the scraped URL first, then
                # a win64 variant (in case the page still lists a win32 path
                # that returns HTTP 404 after the site switched to 64-bit).
                candidates = [url]
                if "win32" in url.lower():
                    candidates.append(url.lower().replace("win32", "win64"))
                    candidates.append(url.lower().replace("win32", "x64"))
                elif "_32" in url:
                    candidates.append(url.replace("_32", "_64"))

                for candidate_url in candidates:
                    try:
                        verify_req = urllib.request.Request(
                            candidate_url, method="HEAD",
                            headers={"User-Agent": "Mozilla/5.0"},
                        )
                        with urllib.request.urlopen(verify_req, timeout=10) as vresp:
                            if vresp.status == 200:
                                print(f"UModel: verified download URL: {candidate_url}")
                                return candidate_url
                            print(f"UModel: URL returned {vresp.status}, skipping: {candidate_url}")
                    except Exception as verify_exc:
                        print(f"UModel: URL verification failed for {candidate_url}: {verify_exc}")
    except Exception as exc:
        print(f"UModel: could not scrape download page: {exc}")

    # Fallback: try the known direct download URL on gildor.org first, then
    # GitHub best-effort URLs.  The gildor.org zip contains both 32-bit and
    # 64-bit binaries.  UModel binaries are NOT published on GitHub releases
    # (the project uses gildor2/UEViewer on GitHub, which has no binary
    # releases), so the GitHub URLs are kept only as a last-resort attempt.
    fallback_urls = [
        "https://www.gildor.org/downloads/umodel/umodel_win32.zip",
        "https://github.com/gildor2/UEViewer/releases/latest/download/UModel_Win64.zip",
        "https://github.com/gildor2/UEViewer/releases/latest/download/UModel.zip",
    ]
    for fallback_url in fallback_urls:
        try:
            print(f"UModel: trying fallback URL: {fallback_url}")
            req = urllib.request.Request(fallback_url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    print(f"UModel: fallback URL available: {fallback_url}")
                    return fallback_url
        except Exception:
            continue
    
    return None


def _manual_install_instructions(tool_dir: Path) -> str:
    """Return the standardised manual-install instructions string.

    Used in every failure path so the message is always consistent.
    """
    return (
        f"UModel requires manual download. Please:\n"
        f"1. Visit {_DOWNLOAD_PAGE}\n"
        f"2. Download the latest UModel build\n"
        f"3. Extract to: {tool_dir}\n"
        f"4. Ensure '{_EXE_NAME}' is in that directory\n\n"
        f"Credit: UModel by Konstantin Nosov (Gildor)"
    )


def download_latest() -> tuple[bool, str]:
    """Download UModel from gildor.org to the tool directory.

    Tries to find the download URL by scraping the official project page.
    On success, saves the installation directory to add-on preferences so it
    is remembered across Blender restarts.

    Credit: UModel by Konstantin Nosov (Gildor) - https://www.gildor.org/en/projects/umodel
    """
    tool_dir = get_tool_dir()

    if tool_dir.exists() and (tool_dir / _EXE_NAME).exists():
        return True, f"UModel already exists at {tool_dir}"

    tool_dir.parent.mkdir(parents=True, exist_ok=True)

    # Try to discover the download URL from the project page
    scraped_url = _find_download_url()
    candidates: list[str] = []
    if scraped_url:
        candidates.append(scraped_url)

    if not candidates:
        return False, _manual_install_instructions(tool_dir)

    last_error = None
    for url in candidates:
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                zip_path = Path(tmpdir) / "umodel.zip"
                print(f"Downloading UModel from {url}...")
                urllib.request.urlretrieve(url, zip_path)

                with zipfile.ZipFile(zip_path) as zf:
                    zf.extractall(tool_dir)

                # Executable may be nested inside a sub-directory
                umodel_exe = tool_dir / _EXE_NAME
                if not umodel_exe.exists():
                    for exe in tool_dir.rglob(_EXE_NAME):
                        parent = exe.parent
                        for item in parent.iterdir():
                            shutil.move(str(item), str(tool_dir / item.name))
                        break

            # Persist the installation path so it survives restarts
            try:
                from . import preferences as _prefs
                _prefs.set_umodel_path(str(tool_dir))
                print(f"✓ UModel path saved to preferences: {tool_dir}")
            except Exception as e:
                print(f"Warning: UModel downloaded but path not saved to prefs: {e}")

            # Wire into add-on preferences immediately (no Blender restart needed)
            try:
                from . import tool_installers as _ti
                _ti._configure_tool_paths()
            except Exception:
                pass

            return True, f"Downloaded UModel to {tool_dir}. Credit: Konstantin Nosov (Gildor)"
        except Exception as exc:
            last_error = str(exc)
            print(f"  ✗ Failed to download from {url}: {exc}")
            continue

    error_msg = (
        f"Failed to download UModel: {last_error or 'unknown error'}\n\n"
        + _manual_install_instructions(tool_dir)
    )
    return False, error_msg


def open_download_page() -> tuple[bool, str]:
    """Open the official UModel download page in the user's browser."""
    import webbrowser

    url = "https://www.gildor.org/en/projects/umodel"
    try:
        webbrowser.open(url)
        return True, (
            f"Opened UModel download page. After downloading, extract to: {get_tool_dir()}\n\n"
            f"Credit: UModel by Konstantin Nosov (Gildor)"
        )
    except Exception as e:
        return False, f"Failed to open browser: {str(e)}"


def register() -> None:
    """No-op to fit add-on module lifecycle."""
    return None


def unregister() -> None:
    """No-op to fit add-on module lifecycle."""
    return None
