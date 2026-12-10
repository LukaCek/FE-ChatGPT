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
SHARED_OUTPUT = Path("/var/lib/fe-generated-pdfs")
SHARED_SUBDIR = Path("Ustvarjeni-PDF-ji")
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


def _open_output(fe_root: Path, output_root: Path, shared_output: Path, subject: str):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    root = fe_root.resolve(strict=True)
    visible = root / SHARED_SUBDIR
    try:
        box = os.open(shared_output, flags)
    except FileNotFoundError:
        # Simple Compose: when FE itself is explicitly writable, use a fixed
        # directory there. Separate mounts remain supported for read-only FE.
        if not fe_root_is_read_only(root):
            root_fd = os.open(root, flags)
            try:
                try:
                    os.mkdir(SHARED_SUBDIR, mode=0o750, dir_fd=root_fd)
                except FileExistsError:
                    pass
                box = os.open(SHARED_SUBDIR, flags, dir_fd=root_fd)
            finally:
                os.close(root_fd)
        else:
            relative = Path("1-semester") / subject / SUBDIR
            legacy_visible = root / relative
            if legacy_visible.resolve(strict=True) != legacy_visible:
                raise OSError("Untrusted FE output path")
            fd = os.open(output_root / subject, flags)
            try:
                if not os.path.samestat(os.fstat(fd), legacy_visible.stat(follow_symlinks=False)):
                    raise OSError("Output mount mismatch")
            except BaseException:
                os.close(fd)
                raise
            return fd, relative
    try:
        if visible.resolve(strict=True) != visible or not os.path.samestat(
            os.fstat(box), visible.stat(follow_symlinks=False)
        ):
            raise OSError("Shared output mount mismatch")
        try:
            os.mkdir(subject, mode=0o750, dir_fd=box)
        except FileExistsError:
            pass
        fd = os.open(subject, flags, dir_fd=box)
        try:
            if not os.path.samestat(os.fstat(fd), (visible / subject).stat(follow_symlinks=False)):
                raise OSError("Shared course folder mismatch")
        except BaseException:
            os.close(fd)
            raise
        return fd, SHARED_SUBDIR / subject
    finally:
        os.close(box)


def fe_root_is_read_only(root: Path) -> bool:
    try:
        return bool(os.statvfs(root).f_flag & os.ST_RDONLY)
    except OSError:
        return True


def save_generated_pdf(
    subject: str, label: str, content_base64: str, fe_root: Path,
    *, output_root: Path = OUTPUT_ROOT, shared_output: Path = SHARED_OUTPUT,
) -> dict:
    if not enabled():
        return _failure("disabled", "Shranjevanje učnih PDF-jev ni omogočeno.")
    if subject not in COURSES:
        return _failure("invalid_subject", "Izberi enega od podprtih predmetov prvega semestra.")
    if not _SLUG.fullmatch(label):
        return _failure("invalid_label", "Ime naj ima do 64 malih ASCII črk, številk ali vezajev.")
    try:
        data, pages = _get_pdf(content_base64)
    except ValueError as exc:
        return _failure("invalid_pdf", str(exc))
    try:
        directory_fd, rel = _open_output(fe_root, output_root, shared_output, subject)
    except (OSError, RuntimeError):
        return _failure("not_configured", "Mapa za ustvarjene PDF-je ni dostopna za zapis. Preveri priklop in pravice.")
    try:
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
