"""Runtime settings. Everything is overridable with ORCA_* environment variables."""
from __future__ import annotations

import os
import secrets
from pathlib import Path


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(os.environ.get("ORCA_DATA_DIR", Path.home() / ".orca")).expanduser()
        self.host = os.environ.get("ORCA_HOST", "127.0.0.1")
        self.port = int(os.environ.get("ORCA_PORT", "8080"))
        self.dev = os.environ.get("ORCA_DEV") == "1"
        self.extra_origins = [o.strip() for o in os.environ.get("ORCA_ALLOWED_ORIGINS", "").split(",") if o.strip()]
        if self.dev:
            self.extra_origins += ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.data_dir / 'orca.db'}"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.data_dir.chmod(0o700)
        except OSError:
            pass

    def load_token(self) -> str:
        """Access token: ORCA_TOKEN, else a random one persisted (0600) in the data dir."""
        env = os.environ.get("ORCA_TOKEN")
        if env:
            return env
        self.ensure_dirs()
        f = self.data_dir / "token"
        if f.exists() and f.read_text().strip():
            return f.read_text().strip()
        tok = secrets.token_urlsafe(32)
        f.write_text(tok)
        try:
            f.chmod(0o600)
        except OSError:
            pass
        return tok


settings = Settings()
