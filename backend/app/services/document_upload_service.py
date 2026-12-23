import asyncio
from io import BytesIO
from pathlib import Path
import re
from uuid import UUID, uuid4
from zipfile import BadZipFile, ZipFile, is_zipfile

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.documents import DocumentUploadRecord
from app.schemas.documents import DocumentUploadResponse

ALLOWED_FILE_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
REQUIRED_DOCX_FILES = {
    "[Content_Types].xml",
    "word/document.xml",
}

settings = get_settings()
_INITIAL_UPLOAD_DIRECTORY = settings.upload_dir
_INITIAL_MAX_FILE_SIZE = settings.max_upload_size_bytes
UPLOAD_DIRECTORY = _INITIAL_UPLOAD_DIRECTORY
MAX_FILE_SIZE = _INITIAL_MAX_FILE_SIZE


def _effective_upload_directory() -> Path:
    if UPLOAD_DIRECTORY != _INITIAL_UPLOAD_DIRECTORY:
        return UPLOAD_DIRECTORY
    return get_settings().upload_dir


def _effective_max_file_size() -> int:
    if MAX_FILE_SIZE != _INITIAL_MAX_FILE_SIZE:
        return MAX_FILE_SIZE
    return get_settings().max_upload_size_bytes


def validate_file_content(file_extension: str, file_content: bytes) -> None:
    """Check that the uploaded bytes match the selected file format."""
    if file_extension == ".pdf":
        if not file_content.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The uploaded file does not appear to be a valid PDF.",
            )
        return

    if not is_zipfile(BytesIO(file_content)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file does not appear to be a valid DOCX file.",
        )

    try:
        with ZipFile(BytesIO(file_content)) as docx_archive:
            archived_files = set(docx_archive.namelist())
    except BadZipFile as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded DOCX file is corrupted.",
        ) from exc

    if not REQUIRED_DOCX_FILES.issubset(archived_files):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded ZIP does not contain a valid Word document.",
        )


_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_UPLOAD_CHUNK_SIZE = 65_536


def _sanitize_original_filename(raw_filename: str) -> str:
    # Strip both POSIX and Windows directory components and control characters.
    leaf = raw_filename.replace("\\", "/").rsplit("/", 1)[-1]
    return _CONTROL_CHARS_RE.sub("", leaf).strip()


async def _read_bounded_upload(file: UploadFile, max_bytes: int) -> bytes:
    """Read upload stream in fixed chunks, failing closed as soon as max_bytes is exceeded."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_UPLOAD_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"The uploaded file is larger than {get_settings().max_upload_size_mb} MB.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _validate_and_write_upload(
    *,
    file_extension: str,
    file_content: bytes,
    upload_dir: Path,
    document_id: UUID,
) -> tuple[str, Path]:
    validate_file_content(file_extension, file_content)
    try:
        upload_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The server could not create the upload directory.",
        ) from exc

    stored_filename = f"{document_id}{file_extension}"
    stored_path = upload_dir / stored_filename
    try:
        stored_path.write_bytes(file_content)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The server could not save the uploaded file.",
        ) from exc
    return stored_filename, stored_path


async def process_document_upload(
    file: UploadFile,
    db: Session,
) -> DocumentUploadResponse:
    """Validate, store, and persist metadata for one uploaded document."""
    try:
        if not file.filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The uploaded file must have a filename.",
            )

        safe_filename = _sanitize_original_filename(file.filename)
        if not safe_filename or safe_filename in {".", ".."}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The uploaded file must have a valid filename.",
            )

        file_extension = Path(safe_filename).suffix.lower()
        if file_extension not in ALLOWED_FILE_TYPES:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Only PDF and DOCX files are supported.",
            )

        expected_content_type = ALLOWED_FILE_TYPES[file_extension]
        if file.content_type != expected_content_type:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"The uploaded {file_extension} file has an unsupported MIME type.",
            )

        file_content = await _read_bounded_upload(file, _effective_max_file_size())
        if not file_content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The uploaded file is empty.",
            )

        document_id = uuid4()
        upload_dir = _effective_upload_directory()
        stored_filename, stored_path = await asyncio.to_thread(
            _validate_and_write_upload,
            file_extension=file_extension,
            file_content=file_content,
            upload_dir=upload_dir,
            document_id=document_id,
        )

        upload_record = DocumentUploadRecord(
            id=document_id,
            original_filename=safe_filename,
            stored_filename=stored_filename,
            file_extension=file_extension,
            mime_type=expected_content_type,
            size_bytes=len(file_content),
            status="uploaded",
        )

        try:
            db.add(upload_record)
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            try:
                stored_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="The server could not save the document metadata.",
            ) from exc

        return DocumentUploadResponse(
            document_id=document_id,
            original_filename=safe_filename,
            stored_filename=stored_filename,
            size_bytes=len(file_content),
            status="uploaded",
        )
    finally:
        await file.close()
