"""Opt-in, append-only worksheet delivery to narrowly mounted directories."""
from __future__ import annotations

import base64
import binascii
import fcntl
import hashlib
import os
import re
import stat
import uuid
from pathlib import Path

import pymupdf

COURSES = frozenset({"01_MAT", "02_FIZ_MiT", "03_PROG", "04_ELE"})
SUBDIR = Path("Naloge") / "Ustvarjeni-PDF-ji"
OUTPUT_ROOT = Path("/var/lib/fe-pdf-uploads")
MAX_BYTES = 2 * 1024 * 1024
MAX_PAGES = 20
MAX_ENCODED = ((MAX_BYTES + 2) // 3) * 4
_SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?")
_XREF_KEYS = {"AA", "JS", "JavaScript", "OpenAction", "EmbeddedFiles", "RichMediaContent", "XFA"}


def enabled() -> bool:
    return os.environ.get("FE_GENERATED_PDF_UPLOADS") == "1"


def _failure(code: str, message: str) -> dict:
    return {"ok": False, "error": code, "message": message}


def _get_pdf(payload: str) -> tuple[bytes, int]:
    if len(payload) > MAX_ENCODED:
        raise ValueError("PDF je večji od 2 MiB.")
    try:
        data = base64.b64decode(payload, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Pričakovan je veljaven standardni Base64 brez predpone.") from exc
    if len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
        raise ValueError("Pričakovan je PDF do 2 MiB.")
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if not pdf.is_pdf or pdf.is_repaired or pdf.needs_pass or not 1 <= len(pdf) <= MAX_PAGES:
                raise ValueError("PDF mora biti nepoškodovan, brez gesla in imeti 1–20 strani.")
            if pdf.xref_length() > 4096 or pdf.embfile_count():
                raise ValueError("PDF vsebuje preveč objektov ali vdelane datoteke.")
            for xref in range(1, pdf.xref_length()):
                if _XREF_KEYS.intersection(pdf.xref_get_keys(xref)):
                    raise ValueError("PDF z aktivno vsebino ni dovoljen.")
            return data, len(pdf)
    except RuntimeError as exc:
        raise ValueError("Datoteke ni mogoče prebrati kot PDF.") from exc


def _same_contents(fd: int, name: str, expected: bytes) -> bool:
    existing_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(existing_fd, "rb") as stream:
        return stat.S_ISREG(os.fstat(stream.fileno()).st_mode) and stream.read(len(expected) + 1) == expected


def save_generated_pdf(
    subject: str, label: str, content_base64: str, fe_root: Path,
    *, output_root: Path = OUTPUT_ROOT,
) -> dict:
    if not enabled():
        return _failure("disabled", "Shranjevanje učnih PDF-jev ni omogočeno.")
    if subject not in COURSES:
        return _failure("invalid_subject", "Izberi enega od podprtih predmetov prvega semestra.")
    if not _SLUG.fullmatch(label):
        return _failure("invalid_label", "Ime naj ima do 64 malih ASCII črk, številk ali vezajev.")
    rel = Path("1-semester") / subject / SUBDIR
    alias = output_root / subject
    try:
        # Only a real, pre-mounted directory at the exact intended FE destination
        # can receive files. Do not follow symlinks or create any directories.
        canonical_root = fe_root.resolve(strict=True)
        visible = canonical_root / rel
        if visible.resolve(strict=True) != visible:
            return _failure("not_configured", "Podmapa predmeta ni pravilno priklopljena.")
        directory_fd = os.open(alias, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except (OSError, RuntimeError):
        return _failure("not_configured", "Podmapa predmeta ni pravilno priklopljena.")
    try:
        try:
            if not os.path.samestat(os.fstat(directory_fd), visible.stat(follow_symlinks=False)):
                return _failure("not_configured", "Zapis ni omejen na pravo podmapo predmeta.")
        except OSError:
            return _failure("not_configured", "Podmapa predmeta ni pravilno priklopljena.")
        try:
            data, pages = _get_pdf(content_base64)
        except ValueError as exc:
            return _failure("invalid_pdf", str(exc))
        # Content-derived name makes retries idempotent, even if a label changes.
        suffix = f"-{hashlib.sha256(data).hexdigest()[:20]}.pdf"
        name = f"{label}{suffix}"
        temp = f".fe-pdf-{uuid.uuid4().hex}.tmp"
        owns_temp = False
        duplicate = False
        try:
            fcntl.flock(directory_fd, fcntl.LOCK_EX)
            existing = sorted(x for x in os.listdir(directory_fd) if x.endswith(suffix))
            if existing:
                name = existing[0]
            try:
                duplicate = _same_contents(directory_fd, name, data)
                if not duplicate:
                    return _failure("conflict", "Na cilju je druga datoteka. Nič ni bilo prepisano.")
            except FileNotFoundError:
                new_fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o640, dir_fd=directory_fd)
                owns_temp = True
                with os.fdopen(new_fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    os.link(temp, name, src_dir_fd=directory_fd,
                            dst_dir_fd=directory_fd, follow_symlinks=False)
                except FileExistsError:
                    duplicate = _same_contents(directory_fd, name, data)
                    if not duplicate:
                        return _failure("conflict", "Na cilju je druga datoteka. Nič ni bilo prepisano.")
            os.fsync(directory_fd)
        except OSError:
            return _failure("write_failed", "Shranjevanja ni mogoče potrditi. Varen je ponovni poskus z istim PDF-jem.")
        finally:
            if owns_temp:
                try:
                    os.unlink(temp, dir_fd=directory_fd)
                except OSError:
                    pass
        return {"ok": True, "saved": not duplicate, "duplicate": duplicate,
                "subject": subject, "label": label, "path": (rel / name).as_posix(), "pages": pages}
    finally:
        os.close(directory_fd)
