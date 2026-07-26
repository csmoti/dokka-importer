"""
Dokka Auto-Importer — core logic
Microsoft Graph API version for Windows 11 + Exchange Online.

Can be imported by main.py (tray app) or run standalone:
    python dokka_importer_graph.py
"""

import base64
import json
import logging
import shutil
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import msal
import requests
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

# ---------------------------------------------------------------------------
# Paths — work both when frozen by PyInstaller and when run as .py
# ---------------------------------------------------------------------------

if getattr(sys, "frozen", False):
    _BASE_DIR = Path(sys.executable).parent
else:
    _BASE_DIR = Path(__file__).parent

CONFIG_FILE = _BASE_DIR / "config.json"

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

DEFAULT_CONFIG: dict = {
    "tenant_id": "",
    "client_id": "",
    "client_secret": "",
    "sender_mailbox": "",
    "dokka_email": "",
    "watch_folder": "",
    "allowed_extensions": [".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".xml", ".zip"],
    "file_stable_seconds": 5,
    "file_stable_interval": 1,
    "worker_threads": 4,
}

REQUIRED_FIELDS = [
    "tenant_id", "client_id", "client_secret",
    "sender_mailbox", "dokka_email",
    "watch_folder",
]

# Suffixes appended to filenames to mark their status
_STATUS_SUFFIXES = (" נשלח לדוקה", " נכשל")

GRAPH_SCOPE = ["https://graph.microsoft.com/.default"]
GRAPH_SEND_URL = "https://graph.microsoft.com/v1.0/users/{sender}/sendMail"


def load_config() -> dict:
    """Load config.json. Returns dict or raises on missing required fields."""
    if not CONFIG_FILE.exists():
        save_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)

    cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    # Fill in any missing keys from defaults
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, v)
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_FILE.write_text(
        json.dumps(cfg, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def config_is_complete(cfg: dict) -> tuple[bool, list[str]]:
    """Return (is_complete, list_of_missing_fields)."""
    missing = [k for k in REQUIRED_FIELDS if not cfg.get(k)]
    return (len(missing) == 0, missing)


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(_BASE_DIR / "dokka_importer.log", encoding="utf-8"),
        ],
    )


log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Graph API sender
# ---------------------------------------------------------------------------

class GraphMailSender:
    """
    Wraps a single MSAL ConfidentialClientApplication (with built-in token
    cache) for the lifetime of the process.
    """

    def __init__(self, cfg: dict):
        self._cfg = cfg
        self._app = msal.ConfidentialClientApplication(
            client_id=cfg["client_id"],
            client_credential=cfg["client_secret"],
            authority=f"https://login.microsoftonline.com/{cfg['tenant_id']}",
        )

    def get_token(self) -> str:
        result = self._app.acquire_token_for_client(scopes=GRAPH_SCOPE)
        if "access_token" not in result:
            error = result.get("error_description") or result.get("error") or str(result)
            raise RuntimeError(f"Failed to acquire token: {error}")
        return result["access_token"]

    def send(self, file_path: Path, site_name: str) -> None:
        file_bytes = file_path.read_bytes()
        b64_content = base64.b64encode(file_bytes).decode("ascii")

        subject = f"Dokka Import - {site_name} - {file_path.name}"
        body_text = (
            f"קובץ חדש לייבוא לדוקה\n\n"
            f"אתר/פרויקט: {site_name}\n"
            f"שם קובץ: {file_path.name}\n"
        )

        payload = {
            "message": {
                "subject": subject,
                "body": {"contentType": "Text", "content": body_text},
                "toRecipients": [{"emailAddress": {"address": self._cfg["dokka_email"]}}],
                "attachments": [{
                    "@odata.type": "#microsoft.graph.fileAttachment",
                    "name": file_path.name,
                    "contentBytes": b64_content,
                }],
            },
            "saveToSentItems": False,
        }

        token = self.get_token()
        url = GRAPH_SEND_URL.format(sender=self._cfg["sender_mailbox"])
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=60,
        )
        if resp.status_code != 202:
            raise RuntimeError(f"Graph API returned {resp.status_code}: {resp.text}")


# ---------------------------------------------------------------------------
# File stability check (Windows-aware)
# ---------------------------------------------------------------------------

def _is_unlocked(path: Path) -> bool:
    try:
        with open(path, "rb"):
            return True
    except (PermissionError, OSError):
        return False


def wait_for_stable(path: Path, stable_seconds: int, interval: float) -> bool:
    deadline = time.time() + max(stable_seconds * 4, 30)
    last_size = -1
    stable_since = None

    while time.time() < deadline:
        try:
            size = path.stat().st_size
        except (FileNotFoundError, PermissionError, OSError):
            time.sleep(interval)
            continue

        if size != last_size:
            last_size = size
            stable_since = None
        else:
            if stable_since is None:
                stable_since = time.time()
            elif time.time() - stable_since >= stable_seconds:
                if _is_unlocked(path):
                    return True
                stable_since = None

        time.sleep(interval)

    return False


# ---------------------------------------------------------------------------
# File processing
# ---------------------------------------------------------------------------

def _has_status_suffix(name: str) -> bool:
    stem = Path(name).stem
    return any(stem.endswith(s) for s in _STATUS_SUFFIXES)


def _get_site_name(file_path: Path, watch_folder: Path) -> str:
    try:
        parts = file_path.relative_to(watch_folder).parts
    except ValueError:
        return watch_folder.name
    return parts[0] if len(parts) > 1 else watch_folder.name


def _rename_with_status(file_path: Path, status: str) -> None:
    dest = file_path.parent / f"{file_path.stem}{status}{file_path.suffix}"
    counter = 1
    while dest.exists():
        dest = file_path.parent / f"{file_path.stem}{status} {counter}{file_path.suffix}"
        counter += 1
    for attempt in range(3):
        try:
            shutil.move(str(file_path), str(dest))
            log.info("Renamed -> %s", dest.name)
            return
        except (PermissionError, OSError) as exc:
            if attempt == 2:
                raise
            log.warning("Rename attempt %d/3 failed: %s", attempt + 1, exc)
            time.sleep(1)


def process_file(cfg: dict, sender: GraphMailSender, file_path: Path) -> None:
    allowed = {ext.lower() for ext in cfg["allowed_extensions"]}

    if file_path.suffix.lower() not in allowed:
        log.debug("Skipped (not in allowed extensions): %s", file_path.name)
        return

    if _has_status_suffix(file_path.name):
        log.debug("Skipped (already processed): %s", file_path.name)
        return

    log.info("Detected: %s", file_path)

    if not wait_for_stable(file_path,
                           cfg.get("file_stable_seconds", 5),
                           cfg.get("file_stable_interval", 1)):
        log.warning("Timed out waiting for stable file: %s", file_path.name)
        return

    if not file_path.exists():
        return

    watch_folder = Path(cfg["watch_folder"])
    site_name = _get_site_name(file_path, watch_folder)
    log.info("Sending %s (site: %s) -> %s", file_path.name, site_name, cfg["dokka_email"])

    try:
        sender.send(file_path, site_name)
        log.info("Sent OK: %s", file_path.name)
        _rename_with_status(file_path, " נשלח לדוקה")
    except Exception as exc:
        log.error("Send failed for %s: %s", file_path.name, exc)
        try:
            _rename_with_status(file_path, " נכשל")
        except Exception as rename_exc:
            log.error("Rename also failed: %s", rename_exc)


# ---------------------------------------------------------------------------
# Watchdog event handler
# ---------------------------------------------------------------------------

class _FileHandler(FileSystemEventHandler):
    def __init__(self, cfg: dict, sender: GraphMailSender):
        super().__init__()
        self._cfg = cfg
        self._sender = sender
        self._executor = ThreadPoolExecutor(
            max_workers=cfg.get("worker_threads", 4),
            thread_name_prefix="dokka-worker",
        )
        self._in_flight: set[str] = set()
        self._lock = threading.Lock()

    def _submit(self, path: Path) -> None:
        key = str(path).lower()
        with self._lock:
            if key in self._in_flight:
                return
            self._in_flight.add(key)

        def _task():
            try:
                process_file(self._cfg, self._sender, path)
            finally:
                with self._lock:
                    self._in_flight.discard(key)

        self._executor.submit(_task)

    def on_created(self, event):
        if not event.is_directory:
            path = Path(event.src_path)
            if not _has_status_suffix(path.name):
                self._submit(path)

    def on_moved(self, event):
        if event.is_directory:
            return
        dest = Path(event.dest_path)
        if _has_status_suffix(dest.name):
            return
        try:
            dest.relative_to(Path(self._cfg["watch_folder"]))
        except ValueError:
            return
        self._submit(dest)

    def shutdown(self):
        self._executor.shutdown(wait=False)


# ---------------------------------------------------------------------------
# Watcher — public API used by main.py (tray app)
# ---------------------------------------------------------------------------

class Watcher:
    """Manages the watchdog Observer lifecycle."""

    def __init__(self):
        self._observer: Observer | None = None
        self._handler: _FileHandler | None = None

    def start(self, cfg: dict) -> None:
        """Start watching. Stops any existing watcher first."""
        self.stop()

        Path(cfg["watch_folder"]).mkdir(parents=True, exist_ok=True)

        sender = GraphMailSender(cfg)
        # Verify connectivity before starting
        sender.get_token()

        self._handler = _FileHandler(cfg, sender)
        self._observer = Observer()
        self._observer.schedule(self._handler, cfg["watch_folder"], recursive=True)
        self._observer.start()
        log.info("Watcher started — watching %s", cfg["watch_folder"])

    def stop(self) -> None:
        if self._observer:
            self._observer.stop()
            self._observer.join()
            self._observer = None
        if self._handler:
            self._handler.shutdown()
            self._handler = None
        log.info("Watcher stopped.")

    @property
    def is_running(self) -> bool:
        return self._observer is not None and self._observer.is_alive()


# ---------------------------------------------------------------------------
# Standalone entry point (no tray)
# ---------------------------------------------------------------------------

def main() -> None:
    setup_logging()
    cfg = load_config()

    ok, missing = config_is_complete(cfg)
    if not ok:
        log.error("Missing config fields: %s — edit %s and re-run.", missing, CONFIG_FILE)
        sys.exit(1)

    watcher = Watcher()
    try:
        watcher.start(cfg)
        log.info("Running — press Ctrl+C to stop.")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        watcher.stop()
        log.info("Done.")


if __name__ == "__main__":
    main()
