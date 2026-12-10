import base64
import hashlib
from pathlib import Path

import pymupdf
import pytest

from fe_gradiva import generated_pdf as uploads


@pytest.fixture
def roots(tmp_path, monkeypatch):
    monkeypatch.setenv("FE_GENERATED_PDF_UPLOADS", "1")
    monkeypatch.setattr(uploads, "fe_root_is_read_only", lambda _: True)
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


def shared_call(tmp_path, monkeypatch, pdf, subject, *, matching=True):
    monkeypatch.setenv("FE_GENERATED_PDF_UPLOADS", "1")
    fe = tmp_path / "FE"
    root = fe / uploads.SHARED_SUBDIR
    root.mkdir(parents=True, exist_ok=True)
    shared = root if matching else tmp_path / "wrong"
    shared.mkdir(exist_ok=True)
    return uploads.save_generated_pdf(subject, "ucni-list", base64.b64encode(pdf).decode(),
                                      fe, shared_output=shared, output_root=tmp_path / "off")


@pytest.mark.parametrize("subject", sorted(uploads.COURSES))
def test_shared_directory_creates_course_and_saves_pdf(tmp_path, monkeypatch, pdf, subject):
    first = shared_call(tmp_path, monkeypatch, pdf, subject)
    second = shared_call(tmp_path, monkeypatch, pdf, subject)
    assert first["saved"] and second["duplicate"]
    assert first["path"] == second["path"]
    target = tmp_path / "FE" / first["path"]
    assert target.parent.name == subject
    assert target.read_bytes() == pdf


def test_wrong_shared_directory_is_not_used(tmp_path, monkeypatch, pdf):
    response = shared_call(tmp_path, monkeypatch, pdf, "01_MAT", matching=False)
    assert response["error"] == "not_configured"
    assert not list((tmp_path / "wrong").iterdir())


def test_shared_subject_folder_must_be_directory(tmp_path, monkeypatch, pdf):
    generated = tmp_path / "FE" / uploads.SHARED_SUBDIR
    generated.mkdir(parents=True)
    (generated / "01_MAT").write_text("obstoječa datoteka")
    response = shared_call(tmp_path, monkeypatch, pdf, "01_MAT")
    assert response["error"] == "not_configured"
    assert (generated / "01_MAT").read_text() == "obstoječa datoteka"


@pytest.mark.parametrize("subject", sorted(uploads.COURSES))
def test_writable_fe_without_output_mount_creates_folders(tmp_path, monkeypatch, pdf, subject):
    monkeypatch.setenv("FE_GENERATED_PDF_UPLOADS", "1")
    fe = tmp_path / "FE"
    fe.mkdir()
    original = fe / "izvirnik.pdf"
    original.write_bytes(b"existing course material")
    kwargs = dict(shared_output=tmp_path / "absent", output_root=tmp_path / "also-absent")
    encoded = base64.b64encode(pdf).decode()
    first = uploads.save_generated_pdf(subject, "ucni-list", encoded, fe, **kwargs)
    retry = uploads.save_generated_pdf(subject, "isto", encoded, fe, **kwargs)
    assert first["saved"] and retry["duplicate"]
    assert first["path"] == retry["path"]
    target = fe / first["path"]
    assert target.parent == fe / uploads.SHARED_SUBDIR / subject
    assert target.read_bytes() == pdf
    assert original.read_bytes() == b"existing course material"


def test_writable_fe_is_untouched_when_upload_disabled(tmp_path, monkeypatch, pdf):
    monkeypatch.delenv("FE_GENERATED_PDF_UPLOADS", raising=False)
    assert uploads.save_generated_pdf("01_MAT", "ucni-list", base64.b64encode(pdf).decode(),
                                      tmp_path, shared_output=tmp_path / "absent")["error"] == "disabled"
    assert not list(tmp_path.iterdir())
