"""Documents service ports (section 8.3): object storage, malware scanning and PDF rendering.

Local: files under CONCIERGE_OBJECT_STORE_PATH, a fake scanner that flags the EICAR test string, and WeasyPrint.
Deployed: S3-compatible storage (MinIO or provider) through the platform documents service and a ClamAV daemon.
"""

from __future__ import annotations

import asyncio
import hashlib
import struct
from pathlib import Path
from typing import Protocol

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

ALLOWED_TYPES = {
    "application/pdf": (b"%PDF",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (b"PK\x03\x04",),
    "audio/ogg": (b"OggS",),
}


def sniff(data: bytes, declared: str) -> str | None:
    """Return the declared type only if the bytes match it (content sniffing, section 7.1)."""
    sigs = ALLOWED_TYPES.get(declared)
    if not sigs:
        return None
    return declared if any(data.startswith(s) for s in sigs) else None


class ObjectStore(Protocol):
    async def put(self, key: str, data: bytes) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...


class LocalObjectStore:
    def __init__(self, root: str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("invalid key")
        return p

    async def put(self, key: str, data: bytes) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(p.write_bytes, data)

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)

    async def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class MalwareScanner(Protocol):
    async def scan(self, data: bytes) -> bool:
        """True when clean."""
        ...


class FakeScanner:
    async def scan(self, data: bytes) -> bool:
        return EICAR not in data


class ClamdScanner:
    """ClamAV INSTREAM protocol over TCP."""

    def __init__(self, host: str, port: int) -> None:
        self.host, self.port = host, port

    async def scan(self, data: bytes) -> bool:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 5)
        try:
            writer.write(b"zINSTREAM\0")
            for i in range(0, len(data), 64 * 1024):
                chunk = data[i : i + 64 * 1024]
                writer.write(struct.pack("!L", len(chunk)) + chunk)
            writer.write(struct.pack("!L", 0))
            await writer.drain()
            reply = await asyncio.wait_for(reader.read(4096), 30)
        finally:
            writer.close()
        return reply.rstrip(b"\0").endswith(b"OK")


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def render_pdf(html: str) -> bytes:
    """Render self-contained HTML to PDF. Network and file fetches are refused (no SSRF through documents)."""
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher

    # Only inline data: URIs are allowed; http(s) and file URLs are refused before any request is made.
    return HTML(string=html, url_fetcher=URLFetcher(allowed_protocols={"data"})).write_pdf()  # type: ignore[no-any-return]
