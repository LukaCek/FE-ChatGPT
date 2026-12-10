import base64
import hashlib
from pathlib import Path

import pymupdf
import pytest

from fe_gradiva import generated_pdf as uploads


@pytest.fixture
def roots(tmp_path, monkeypatch):
    monkeypatch.setenv("FE_GENERATED_PDF_UPLOADS", "1")
    fe = tmp_path / "FE"
    rw = tmp_path / "uploads"
    rw.mkdir()
    def prepare(subject, wrong=False):
        target = fe / "1-semester" / subject / uploads.SUBDIR
        target.mkdir(parents=True)
        return target
    return fe, rw, prepare


@pytest.fixture
def pdf():
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 30), "Testni ucni list")
        return doc.tobytes()


def call(roots, pdf, subject="01_MAT", label="ucni-list"):
    fe, rw, _ = roots
    return uploads.save_generated_pdf(subject, label,
                                      base64.b64encode(pdf).decode(), fe,
                                      output_root=rw)


@pytest.mark.parametrize("subject", sorted(uploads.COURSES))
def test_each_course_is_supported_and_unmounted_fails_closed(roots, pdf, subject):
    _, _, prepare = roots
    assert call(roots, pdf, subject)["error"] == "not_configured"
    target = prepare(subject)
    assert call(roots, pdf, subject)["error"] == "not_configured"
    assert not list(target.iterdir())


def test_disabled_and_unknown_subject(roots, pdf, monkeypatch):
    assert call(roots, pdf, "99_TEST")["error"] == "invalid_subject"
    monkeypatch.delenv("FE_GENERATED_PDF_UPLOADS")
    assert call(roots, pdf)["error"] == "disabled"


def test_invalid_label_and_invalid_pdf_are_rejected(roots, pdf, monkeypatch):
    _, rw, prepare = roots
    target = prepare("01_MAT")
    (rw / "01_MAT").mkdir()
    monkeypatch.setattr(uploads.os.path, "samestat", lambda *_: True)
    assert call(roots, pdf, label="Osebni zapiski")["error"] == "invalid_label"
    assert call(roots, b"not a document")["error"] == "invalid_pdf"
    assert not list((rw / "01_MAT").iterdir())
    assert not list(target.iterdir())


def test_file_written_atomically_and_retry_deduplicated(roots, pdf, monkeypatch):
    fe, rw, prepare = roots
    prepare("04_ELE")
    alias = rw / "04_ELE"
    alias.mkdir()
    # The kernel inode comparison is tested with real directories elsewhere;
    # unit tests cannot make dual bind mounts without elevated privileges.
    monkeypatch.setattr(uploads.os.path, "samestat", lambda *_: True)
    first = call(roots, pdf, subject="04_ELE")
    second = call(roots, pdf, subject="04_ELE", label="drugo-ime")
    assert first["saved"] and second["duplicate"]
    assert first["path"] == second["path"]
    file = alias / Path(first["path"]).name
    assert list(alias.iterdir()) == [file]
    assert file.read_bytes() == pdf
    with pymupdf.open(file) as doc:
        assert len(doc) == 1
        assert "Testni ucni list" in doc[0].get_text()


def test_mismatched_destination_is_rejected_without_writing(roots, pdf):
    _, rw, prepare = roots
    target = prepare("01_MAT")
    (rw / "01_MAT").mkdir()
    assert call(roots, pdf)["error"] == "not_configured"
    assert not list(target.iterdir())
    assert not list((rw / "01_MAT").iterdir())


def test_existing_different_file_is_never_overwritten(roots, pdf, monkeypatch):
    _, rw, prepare = roots
    prepare("01_MAT")
    alias = rw / "01_MAT"
    alias.mkdir()
    monkeypatch.setattr(uploads.os.path, "samestat", lambda *_: True)
    name = alias / f"ucni-list-{hashlib.sha256(pdf).hexdigest()[:20]}.pdf"
    name.write_bytes(b"existing file")
    assert call(roots, pdf)["error"] == "conflict"
    assert name.read_bytes() == b"existing file"
