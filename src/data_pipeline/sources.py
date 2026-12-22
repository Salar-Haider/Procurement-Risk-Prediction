"""Versioned official source registry and bounded, checksum-verified downloads."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import os
import shutil
import urllib.request
import zipfile


@dataclass(frozen=True)
class Source:
    filename: str
    url: str
    digest: str
    algorithm: str = "sha256"


BPI = Source(
    "BPIChallenge2019CSV.zip",
    "https://icpmconference.org/wp-content/uploads/BPIChallenge2019CSV.zip",
    "372b5a15c30f4a21b370db25b1912cc60ad1104d4198cfd34f8aecb2f4c2425a",
)
ITH_HASHES = {
    "TENDER_NOTICE.csv": "83c319dfafaafbf455da8e105c7414be",
    "AWARDS.csv": "94d84fd67ee6a0a88608f782314fd2f1",
    "ECONOMIC_OPERATOR.csv": "0da008e6c5b22d1a1bb196c4e8b6cfd4",
    "CONTRACT_START.csv": "d2e5f730df31fc42be10a0d72701ac29",
    "CONTRACT_END.csv": "957b2ec936b4dee3ee08f2acbe8bfb69",
    "VARIANTS.csv": "f9e0a93d83720e1981d0e0f1044413f9",
    "SUSPENSIONS.csv": "5a41d7dd7c4d86abdef7e810957f7c4e",
    "TESTING.csv": "3fdde88b7cfce563312ac9f5641dc028",
    "ECONOMIC_FRAME.csv": "b9f98e4f023874926a4975258a1e85a3",
    "ITH_db_catalogue.sql": "01f324f7780d951a8d9dd7360009a8cc",
}
ITH = tuple(
    Source(name, f"https://zenodo.org/records/12179651/files/{name}?download=1", md5, "md5")
    for name, md5 in ITH_HASHES.items()
)


def digest_file(path: Path, algorithm: str = "sha256") -> str:
    h = hashlib.new(algorithm)
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify(path: Path, source: Source) -> None:
    actual = digest_file(path, source.algorithm)
    if actual != source.digest:
        raise ValueError(f"Checksum mismatch: {path.name}. Keep the file for investigation; do not ingest it.")


def fetch(source: Source, directory: Path) -> Path:
    """Never replace an existing raw file; reject mismatch and publish only verified bytes."""
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / source.filename
    if destination.exists():
        verify(destination, source)
        print(f"Verified existing {source.filename}", flush=True)
        return destination
    partial = destination.with_suffix(destination.suffix + ".part")
    if partial.exists():
        partial.unlink()
    print(f"Downloading {source.filename} from official source...", flush=True)
    try:
        req = urllib.request.Request(source.url, headers={"User-Agent": "ProcurementRiskResearch/1.0"})
        with urllib.request.urlopen(req, timeout=120) as response, partial.open("wb") as out:
            total = 0
            next_print = 64 * 1024 * 1024
            while chunk := response.read(1024 * 1024):
                out.write(chunk)
                total += len(chunk)
                if total >= next_print:
                    print(f"  {total / (1024**2):.0f} MiB downloaded", flush=True)
                    next_print += 64 * 1024 * 1024
        verify(partial, source)
        # Atomic publication; hard link fails rather than replacing an existing file.
        os.link(partial, destination)
    finally:
        partial.unlink(missing_ok=True)
    return destination


def extract_bpi(archive: Path, destination: Path) -> Path:
    """Extract the one known official member. Never extract arbitrary archive paths."""
    verify(archive, BPI)
    member = "BPI_Challenge_2019.csv"
    temp = destination.with_suffix(".csv.part")
    with zipfile.ZipFile(archive) as z:
        info = z.getinfo(member)
        if info.file_size != 527_457_189:
            raise ValueError("Unexpected BPI CSV size")
        if destination.exists():
            # Compare the existing extract with the archive, not just its size.
            h = hashlib.sha256()
            with z.open(info) as inp:
                for block in iter(lambda: inp.read(1024 * 1024), b""):
                    h.update(block)
            if digest_file(destination) != h.hexdigest():
                raise ValueError("Existing BPI extract does not match archive")
            return destination
        try:
            with z.open(info) as inp, temp.open("wb") as out:
                shutil.copyfileobj(inp, out, 1024 * 1024)
            os.link(temp, destination)
        finally:
            temp.unlink(missing_ok=True)
    return destination
