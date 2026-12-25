from io import BytesIO
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.services import document_upload_service


client = TestClient(app)


def make_docx_content() -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types />")
        archive.writestr("word/document.xml", "<document />")
    return buffer.getvalue()


def test_upload_pdf_saves_file_with_uuid_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(document_upload_service, "UPLOAD_DIRECTORY", tmp_path)
    content = b"%PDF-1.4\n%%EOF"

    response = client.post(
        "/documents/upload",
        files={"file": ("invoice.pdf", content, "application/pdf")},
    )

    assert response.status_code == 201
    body = response.json()
    UUID(body["document_id"])
    assert body["stored_filename"].endswith(".pdf")
    assert (tmp_path / body["stored_filename"]).read_bytes() == content


def test_reject_docx_upload_with_415(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(document_upload_service, "UPLOAD_DIRECTORY", tmp_path)
    content = make_docx_content()

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "packing-list.docx",
                content,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 415
    assert response.json()["detail"] == "Only PDF files are supported."
    assert list(tmp_path.iterdir()) == []


def test_reject_spoofed_pdf_magic_bytes_with_400(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(document_upload_service, "UPLOAD_DIRECTORY", tmp_path)

    response = client.post(
        "/documents/upload",
        files={"file": ("fake.pdf", b"not actually a pdf", "application/pdf")},
    )

    assert response.status_code == 400
    assert "valid PDF" in response.json()["detail"]


def test_reject_file_with_wrong_mime_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(document_upload_service, "UPLOAD_DIRECTORY", tmp_path)

    response = client.post(
        "/documents/upload",
        files={"file": ("invoice.pdf", b"%PDF-1.4\n%%EOF", "text/plain")},
    )

    assert response.status_code == 415


def test_upload_and_extraction_capability_parity() -> None:
    """Every accepted upload extension must be supported by PDF extraction/preview."""
    assert set(document_upload_service.ALLOWED_FILE_TYPES.keys()) == {".pdf"}
