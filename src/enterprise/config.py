"""Local runtime settings. Model and database credentials never enter HTTP inputs."""
import os
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class Settings:
    database_url: str
    data_root: Path | None = None
    model_run: str | None = None
    trust_local_model: bool = False
    threads: int = 2

    @classmethod
    def from_env(cls):
        url = os.environ.get("PRP_DATABASE_URL", "")
        if not url.startswith("postgresql+psycopg://"):
            raise RuntimeError("Set PRP_DATABASE_URL to the dedicated PostgreSQL runtime connection")
        threads = int(os.environ.get("PRP_THREADS", "2"))
        if not 1 <= threads <= 4:
            raise RuntimeError("PRP_THREADS must be between 1 and 4")
        root = os.environ.get("PRP_DATA_ROOT")
        return cls(url, Path(root) if root else None, os.environ.get("PRP_MODEL_RUN"),
                   os.environ.get("PRP_TRUST_LOCAL_MODEL") == "1", threads)
