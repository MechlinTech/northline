from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse

from app.modules.resumes.parse_service import ParseInProgressError
from app.modules.resumes.schemas import (
    ParsedResumeResponse,
    ResumeListResponse,
    ResumeResponse,
    ResumeUpdateRequest,
)
from app.modules.resumes.service import ResumeService, resume_service
from app.workers.tasks.resumes import enqueue_resume_parse

router = APIRouter(tags=["Resumes"])


_resume_service = resume_service


def _get_service() -> ResumeService:
    return _resume_service


def _get_require_auth():
    from app.core.middleware import require_auth

    return require_auth


@router.post("", response_model=ResumeResponse, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    file: UploadFile = File(...),
    description: str | None = Form(None),
    user_id: str = Depends(_get_require_auth()),
    service: ResumeService = Depends(_get_service),
):
    """Upload a PDF or DOCX resume and queue automatic parsing.

    - Validates file type (PDF/DOCX), size (max 10 MB), extension, and magic bytes.
    - Stores the file bytes in PostgreSQL (``resume_files``).
    - Persists metadata in PostgreSQL with ``parse_status=PENDING``.
    - Enqueues a Celery task; the persisted PENDING status is the source of truth.
    """
    content = await file.read()

    if not content:
        raise HTTPException(status_code=400, detail="Empty file")

    file_type = file.content_type or ""

    try:
        data = service.upload_resume(
            user_id=user_id,
            file_name=file.filename or "resume",
            content=content,
            file_type=file_type,
            description=description,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e

    # Persisted PENDING status is the source of truth. If enqueueing fails the
    # row stays PENDING and the Celery recovery task will retry it.
    enqueue_resume_parse(data["id"])

    return ResumeResponse(**data)


@router.get("", response_model=ResumeListResponse)
async def list_resumes(
    user_id: str = Depends(_get_require_auth()),
    service: ResumeService = Depends(_get_service),
):
    """List all resumes belonging to the authenticated user."""
    resumes_data = service.list_resumes(user_id)
    return ResumeListResponse(resumes=[ResumeResponse(**r) for r in resumes_data])


@router.get("/{resume_id}", response_model=ResumeResponse)
async def get_resume(
    resume_id: str,
    user_id: str = Depends(_get_require_auth()),
    service: ResumeService = Depends(_get_service),
):
    """Retrieve metadata for a specific resume."""
    try:
        data = service.get_resume(user_id, resume_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    return ResumeResponse(**data)


@router.post(
    "/{resume_id}/parse",
    response_model=ParsedResumeResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def parse_resume(
    resume_id: str,
    user_id: str = Depends(_get_require_auth()),
    service: ResumeService = Depends(_get_service),
):
    """Manually trigger parsing or retry a failed parse for an owned resume."""
    try:
        data = service.request_parse(user_id, resume_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ParseInProgressError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e

    enqueue_resume_parse(resume_id)
    return ParsedResumeResponse(**data)


@router.get("/{resume_id}/parsed", response_model=ParsedResumeResponse)
async def get_parsed_resume(
    resume_id: str,
    user_id: str = Depends(_get_require_auth()),
    service: ResumeService = Depends(_get_service),
):
    """Retrieve parsing status and structured resume data."""
    try:
        data = service.get_parsed_resume(user_id, resume_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    return ParsedResumeResponse(**data)


@router.patch("/{resume_id}", response_model=ResumeResponse)
async def update_resume(
    resume_id: str,
    payload: ResumeUpdateRequest,
    user_id: str = Depends(_get_require_auth()),
    service: ResumeService = Depends(_get_service),
):
    """Update resume metadata (currently only description)."""
    try:
        data = service.update_description(user_id, resume_id, payload.description)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    return ResumeResponse(**data)


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume_id: str,
    user_id: str = Depends(_get_require_auth()),
    service: ResumeService = Depends(_get_service),
):
    """Delete a resume (DB metadata + stored file)."""
    try:
        service.delete_resume(user_id, resume_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e

    return


@router.get("/{resume_id}/download", response_class=StreamingResponse)
async def download_resume(
    resume_id: str,
    user_id: str = Depends(_get_require_auth()),
    service: ResumeService = Depends(_get_service),
):
    """Download a resume file from PostgreSQL storage."""
    try:
        content = service.get_resume_content(user_id, resume_id)
        meta = service.get_resume(user_id, resume_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    # Stream the file back to the client
    headers = {"Content-Disposition": f'inline; filename="{meta["file_name"]}"'}
    return StreamingResponse(
        iter([content]),
        media_type=meta["file_type"],
        headers=headers,
    )
