import io
from unittest.mock import MagicMock, patch

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.ai.exceptions import AIRequestError
from app.core.middleware import require_auth
from app.main import app
from app.modules.resumes.parse_service import ParseInProgressError, ResumeParsingService
from app.modules.resumes.parsing import (
    DOCX_MIME,
    PDF_MIME,
    ResumeParsingError,
    extract_text_from_docx,
    extract_text_from_pdf,
    parse_resume_text,
    parse_resume_text_heuristic,
)
from app.modules.resumes.schemas import ParseStatus, ResumeExtraction
from app.modules.resumes.service import _validate_resume_file

TEST_USER_ID = "user-1"


@pytest.fixture(autouse=True)
def override_auth():
    app.dependency_overrides[require_auth] = lambda: TEST_USER_ID
    yield
    app.dependency_overrides.clear()


def _make_test_client():
    return TestClient(app, raise_server_exceptions=False)


def _make_resume_data(**overrides):
    data = {
        "id": "resume-uuid-1",
        "user_id": TEST_USER_ID,
        "file_name": "resume.docx",
        "file_type": DOCX_MIME,
        "file_size": 1024,
        "description": None,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
        "parse_status": "PENDING",
        "parse_error": None,
        "parsed_at": None,
    }
    data.update(overrides)
    return data


def _make_docx(lines: list[str]) -> bytes:
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _make_pdf(text: str) -> bytes:
    """Create a small, valid text PDF without third-party PDF writers."""

    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]

    output = io.BytesIO()
    output.write(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(output.tell())
        output.write(f"{number} 0 obj\n".encode())
        output.write(obj)
        output.write(b"\nendobj\n")

    xref_offset = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n".encode())
    output.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.write(f"{offset:010d} 00000 n \n".encode())
    output.write(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode()
    )
    return output.getvalue()


# ---------------------------------------------------------------------------
# File validation and text extraction
# ---------------------------------------------------------------------------


def test_validate_accepts_pdf_and_docx():
    pdf = _make_pdf("Jane Doe")
    docx = _make_docx(["Jane Doe"])

    assert _validate_resume_file(pdf, PDF_MIME, file_name="resume.pdf") == PDF_MIME
    assert _validate_resume_file(docx, DOCX_MIME, file_name="resume.docx") == DOCX_MIME


def test_validate_accepts_generic_mime_when_extension_is_known():
    docx = _make_docx(["Jane Doe"])
    assert (
        _validate_resume_file(docx, "application/octet-stream", file_name="resume.docx")
        == DOCX_MIME
    )


def test_validate_rejects_legacy_doc():
    with pytest.raises(ValueError, match=r"Legacy \.doc"):
        _validate_resume_file(
            b"\xd0\xcf\x11\xe0legacy", "application/msword", file_name="resume.doc"
        )


def test_validate_rejects_unsupported_mime_type():
    with pytest.raises(ValueError, match="Unsupported file type"):
        _validate_resume_file(b"hello", "text/plain", file_name="resume.txt")


def test_validate_rejects_extension_mismatch():
    with pytest.raises(ValueError, match="does not match declared type"):
        _validate_resume_file(_make_docx(["Jane Doe"]), PDF_MIME, file_name="resume.docx")


def test_validate_rejects_invalid_docx_archive():
    with pytest.raises(ValueError, match="valid DOCX"):
        _validate_resume_file(b"PK\x03\x04not-a-real-zip", DOCX_MIME, file_name="resume.docx")


def test_extract_text_from_pdf():
    text = extract_text_from_pdf(_make_pdf("Jane Doe jane@example.com"))
    assert "Jane Doe" in text
    assert "jane@example.com" in text


def test_extract_text_from_docx_includes_paragraphs_and_tables():
    document = Document()
    document.add_paragraph("Jane Doe")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Skills"
    table.cell(0, 1).text = "Python, FastAPI"
    buffer = io.BytesIO()
    document.save(buffer)

    text = extract_text_from_docx(buffer.getvalue())
    assert "Jane Doe" in text
    assert "Python, FastAPI" in text


def test_extract_text_rejects_empty_pdf_text():
    with pytest.raises(ResumeParsingError, match="No extractable text"):
        extract_text_from_pdf(_make_pdf(""))


# ---------------------------------------------------------------------------
# Structured parsing
# ---------------------------------------------------------------------------


def test_parse_resume_text_extracts_structured_fields():
    text = """Jane Doe
jane@example.com | +1 (555) 123-4567 | https://linkedin.com/in/janedoe
https://github.com/janedoe

Summary
Backend engineer with 6 years of experience building APIs.

Skills
Python, FastAPI, PostgreSQL, Docker

Experience
Senior Software Engineer | Acme Corp | 2020 - Present
- Built and maintained REST APIs.
- Improved database performance.

Software Engineer | Beta Inc | 2018 - 2020
- Developed internal tools.

Education
Bachelor of Science in Computer Science
University of Example | 2014 - 2018

Certifications
AWS Certified Developer

Languages
English, Hindi

Projects
JobMate
Tech: Python, FastAPI
A job search assistant.
"""
    data = parse_resume_text_heuristic(text)

    assert data.name == "Jane Doe"
    assert data.email == "jane@example.com"
    assert data.phone is not None
    assert data.linkedin is not None
    assert data.github is not None
    assert data.summary is not None and "Backend engineer" in data.summary
    assert "Python" in data.skills
    assert "FastAPI" in data.skills
    assert len(data.experience) >= 1
    assert data.experience[0].title == "Senior Software Engineer"
    assert data.experience[0].company == "Acme Corp"
    assert data.experience[0].start_date == "2020"
    assert data.experience[0].end_date == "Present"
    assert len(data.education) == 1
    assert "Computer Science" in (data.education[0].field_of_study or "")
    assert "AWS Certified Developer" in data.certifications
    assert "English" in data.languages
    assert data.projects[0].name == "JobMate"
    assert "Python" in data.projects[0].technologies
    assert "Jane Doe" in data.raw_text


def test_parse_resume_text_extracts_non_cs_skills_from_section():
    text = """Priya Sharma
priya@example.com

Skills
Project Management, Customer Service, Salesforce, Financial Reporting, Patient Care

Experience
Operations Manager | Community Health Clinic | 2019 - Present
- Managed scheduling, budgets, and patient intake.
"""
    data = parse_resume_text_heuristic(text)

    assert {
        "Project Management",
        "Customer Service",
        "Salesforce",
        "Financial Reporting",
        "Patient Care",
    }.issubset(set(data.skills))


def test_parse_resume_text_extracts_inline_non_cs_skills_without_heading():
    text = """Alex Kim
alex@example.com

Proficient in Excel, QuickBooks, Financial Analysis, and Budgeting.

Experience
Staff Accountant | Acme Finance | 2021 - Present
"""
    data = parse_resume_text_heuristic(text)

    assert {
        "Excel",
        "QuickBooks",
        "Financial Analysis",
        "Budgeting",
    }.issubset(set(data.skills))


def test_parse_resume_text_supports_alternate_skill_headings():
    text = """Jordan Lee
jordan@example.com

Areas of Expertise
Patient Care, Phlebotomy, Electronic Health Records

Education
Associate Degree in Nursing
Community College | 2018 - 2020
"""
    data = parse_resume_text_heuristic(text)

    assert {"Patient Care", "Phlebotomy", "Electronic Health Records"}.issubset(set(data.skills))


def test_parse_resume_text_uses_centralized_ai_module():
    extraction = ResumeExtraction(
        name="Jane Doe",
        email="jane@example.com",
        skills=["Python"],
        experience=[{"company": "Acme Corp", "title": "Engineer"}],
    )

    with patch(
        "app.modules.resumes.parsing.ai_client.generate_structured",
        return_value=extraction,
    ) as generate_structured:
        data = parse_resume_text("Jane Doe\njane@example.com\nSkills\nPython")

    assert data.name == "Jane Doe"
    assert data.email == "jane@example.com"
    assert data.skills == ["Python"]
    assert data.experience[0].company == "Acme Corp"
    assert "Jane Doe" in data.raw_text

    args, kwargs = generate_structured.call_args
    assert args[1] is ResumeExtraction
    assert "<resume>" in args[0]
    assert kwargs["temperature"] == 0.0


def test_parse_resume_text_wraps_ai_failures():
    with (
        patch(
            "app.modules.resumes.parsing.ai_client.generate_structured",
            side_effect=AIRequestError("provider unavailable"),
        ),
        pytest.raises(ResumeParsingError, match="AI resume extraction failed"),
    ):
        parse_resume_text("Jane Doe")


def test_parse_resume_text_rejects_empty_text_without_calling_ai():
    with (
        patch("app.modules.resumes.parsing.ai_client.generate_structured") as generate_structured,
        pytest.raises(ResumeParsingError, match="no text to parse"),
    ):
        parse_resume_text("   \n  ")

    generate_structured.assert_not_called()


def test_parse_status_values():
    assert {status.value for status in ParseStatus} == {
        "PENDING",
        "PROCESSING",
        "COMPLETED",
        "FAILED",
    }


# ---------------------------------------------------------------------------
# API: automatic parsing, manual retry, parsed data, and status
# ---------------------------------------------------------------------------


def test_upload_automatically_schedules_parsing():
    client = _make_test_client()
    mock = MagicMock()
    mock.upload_resume.return_value = _make_resume_data()

    with (
        patch("app.modules.resumes.routes._resume_service", mock),
        patch("app.modules.resumes.routes.enqueue_resume_parse") as enqueue,
    ):
        response = client.post(
            "/api/v1/resumes",
            files={"file": ("resume.docx", _make_docx(["Jane Doe"]), DOCX_MIME)},
        )

    assert response.status_code == 201
    assert response.json()["parse_status"] == "PENDING"
    enqueue.assert_called_once_with("resume-uuid-1")
    mock.parse_resume.assert_not_called()


def test_upload_succeeds_when_enqueue_fails():
    client = _make_test_client()
    mock = MagicMock()
    mock.upload_resume.return_value = _make_resume_data()

    with (
        patch("app.modules.resumes.routes._resume_service", mock),
        patch(
            "app.modules.resumes.routes.enqueue_resume_parse",
            return_value=False,
        ),
    ):
        response = client.post(
            "/api/v1/resumes",
            files={"file": ("resume.docx", _make_docx(["Jane Doe"]), DOCX_MIME)},
        )

    # The database row stays PENDING and Celery beat recovery will retry it.
    assert response.status_code == 201
    assert response.json()["parse_status"] == "PENDING"


def test_manual_parse_endpoint_queues_retry():
    client = _make_test_client()
    mock = MagicMock()
    mock.request_parse.return_value = {
        "resume_id": "resume-uuid-1",
        "status": "PENDING",
        "parsed_data": None,
        "error": None,
        "parsed_at": None,
        "attempts": 2,
    }

    with (
        patch("app.modules.resumes.routes._resume_service", mock),
        patch("app.modules.resumes.routes.enqueue_resume_parse") as enqueue,
    ):
        response = client.post("/api/v1/resumes/resume-uuid-1/parse")

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "PENDING"
    assert body["parse_status"] == "PENDING"
    assert body["attempts"] == 2
    assert body["parse_attempts"] == 2
    mock.request_parse.assert_called_once_with(TEST_USER_ID, "resume-uuid-1")
    enqueue.assert_called_once_with("resume-uuid-1")
    mock.parse_resume.assert_not_called()


def test_manual_parse_endpoint_returns_conflict_while_processing():
    client = _make_test_client()
    mock = MagicMock()
    mock.request_parse.side_effect = ParseInProgressError("Resume parsing is already in progress")

    with (
        patch("app.modules.resumes.routes._resume_service", mock),
        patch("app.modules.resumes.routes.enqueue_resume_parse") as enqueue,
    ):
        response = client.post("/api/v1/resumes/resume-uuid-1/parse")

    assert response.status_code == 409
    enqueue.assert_not_called()
    mock.parse_resume.assert_not_called()


def test_manual_parse_endpoint_returns_not_found_for_other_user():
    client = _make_test_client()
    mock = MagicMock()
    mock.request_parse.side_effect = ValueError("Resume not found or access denied")

    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.post("/api/v1/resumes/other-resume/parse")

    assert response.status_code == 404


def test_get_parsed_resume_returns_status_and_data():
    client = _make_test_client()
    mock = MagicMock()
    mock.get_parsed_resume.return_value = {
        "resume_id": "resume-uuid-1",
        "status": "COMPLETED",
        "parsed_data": {
            "name": "Jane Doe",
            "email": "jane@example.com",
            "phone": None,
            "location": None,
            "linkedin": None,
            "github": None,
            "website": None,
            "summary": None,
            "skills": ["Python"],
            "experience": [],
            "education": [],
            "certifications": [],
            "languages": [],
            "projects": [],
            "raw_text": "Jane Doe jane@example.com Python",
        },
        "error": None,
        "parsed_at": "2026-01-01T00:00:00Z",
        "attempts": 1,
    }

    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes/resume-uuid-1/parsed")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "COMPLETED"
    assert body["parse_status"] == "COMPLETED"
    assert body["parsed_data"]["email"] == "jane@example.com"
    assert body["parsed_data"]["skills"] == ["Python"]
    assert body["attempts"] == 1


def test_get_parsed_resume_not_found():
    client = _make_test_client()
    mock = MagicMock()
    mock.get_parsed_resume.side_effect = ValueError("Resume not found or access denied")

    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes/missing/parsed")

    assert response.status_code == 404


def test_parse_endpoints_require_authentication():
    client = _make_test_client()
    app.dependency_overrides.pop(require_auth, None)
    try:
        parse_response = client.post("/api/v1/resumes/resume-uuid-1/parse")
        parsed_response = client.get("/api/v1/resumes/resume-uuid-1/parsed")
    finally:
        app.dependency_overrides[require_auth] = lambda: TEST_USER_ID

    assert parse_response.status_code in (401, 403)
    assert parsed_response.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Parsing service: claim/concurrency, success, and failure handling
# ---------------------------------------------------------------------------


def test_parse_service_skips_job_already_claimed():
    service = ResumeParsingService()

    with (
        patch.object(service, "_claim_job", return_value=None),
        patch.object(service, "_load_content") as load,
    ):
        assert service.parse_resume("resume-uuid-1") is None

    load.assert_not_called()


def test_parse_service_marks_completed_on_success():
    service = ResumeParsingService()
    extraction = ResumeExtraction(
        name="Jane Doe",
        email="jane@example.com",
        skills=["Python", "FastAPI"],
    )

    with (
        patch.object(service, "_claim_job", return_value=(PDF_MIME, "resume.pdf")),
        patch.object(
            service,
            "_load_content",
            return_value=_make_pdf("Jane Doe jane@example.com Skills Python, FastAPI"),
        ),
        patch(
            "app.modules.resumes.parsing.ai_client.generate_structured",
            return_value=extraction,
        ),
        patch.object(service, "_mark_completed") as mark_completed,
    ):
        result = service.parse_resume("resume-uuid-1")

    assert result is not None
    assert result["email"] == "jane@example.com"
    assert any(skill.lower() == "python" for skill in result["skills"])
    assert result["raw_text"]
    mark_completed.assert_called_once()


def test_parse_service_marks_failed_when_ai_extraction_fails():
    service = ResumeParsingService()

    with (
        patch.object(service, "_claim_job", return_value=(PDF_MIME, "resume.pdf")),
        patch.object(
            service,
            "_load_content",
            return_value=_make_pdf("Jane Doe jane@example.com"),
        ),
        patch(
            "app.modules.resumes.parsing.ai_client.generate_structured",
            side_effect=AIRequestError("provider unavailable"),
        ),
        patch.object(service, "_mark_failed") as mark_failed,
    ):
        result = service.parse_resume("resume-uuid-1")

    assert result is None
    mark_failed.assert_called_once()
    assert "provider unavailable" in mark_failed.call_args.args[1]


def test_parse_service_marks_failed_when_file_is_missing():
    service = ResumeParsingService()

    with (
        patch.object(service, "_claim_job", return_value=(PDF_MIME, "resume.pdf")),
        patch.object(
            service,
            "_load_content",
            side_effect=ResumeParsingError("Stored resume file not found"),
        ),
        patch.object(service, "_mark_failed") as mark_failed,
    ):
        result = service.parse_resume("resume-uuid-1")

    assert result is None
    mark_failed.assert_called_once()
    assert "not found" in mark_failed.call_args.args[1]


def test_parse_service_marks_failed_when_extraction_fails():
    service = ResumeParsingService()

    with (
        patch.object(service, "_claim_job", return_value=(PDF_MIME, "resume.pdf")),
        patch.object(service, "_load_content", return_value=b"not a real document"),
        patch.object(service, "_mark_failed") as mark_failed,
    ):
        result = service.parse_resume("resume-uuid-1")

    assert result is None
    mark_failed.assert_called_once()
