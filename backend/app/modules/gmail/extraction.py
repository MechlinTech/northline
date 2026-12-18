"""AI classification and job extraction for Gmail messages.

One structured AI call per candidate email returns its category and, only for
``job_alert`` mail, the jobs it advertises. Extraction is validated before any
database write:

* a job is kept only when it has a title and an application URL that actually
  appears in the email (links are passed to the model and checked afterwards),
  so the model cannot invent a listing or a URL;
* missing fields stay missing — nothing is defaulted or guessed;
* strings are trimmed and bounded to the existing ``jobs`` column limits.
"""

from __future__ import annotations

import json
import logging
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai import ai_client
from app.modules.jobs.providers.common import map_employment_type
from app.modules.jobs.providers.gmail import GmailMessage
from app.modules.jobs.schemas import NormalizedJob

logger = logging.getLogger(__name__)

PROVIDER_NAME = "gmail"

# Prompt budget: Groq rejects oversized requests with HTTP 413, and Gmail
# tracking/redirect links can be kilobytes long each.
_MAX_BODY_CHARS = 8_000
_MAX_JOBS_PER_EMAIL = 20
_MAX_LINKS = 25
_MAX_LINK_CHARS = 500
_MAX_LINKS_CHARS = 3_000


class EmailCategory(StrEnum):
    JOB_ALERT = "job_alert"
    APPLICATION_CONFIRMATION = "application_confirmation"
    INTERVIEW_INVITATION = "interview_invitation"
    REJECTION = "rejection"
    NEWSLETTER = "newsletter"
    OTHER = "other"


class ExtractedJob(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = ""
    company: str | None = None
    location: str | None = None
    description: str | None = None
    employment_type: str | None = None
    application_url: str | None = None


class EmailAnalysis(BaseModel):
    model_config = ConfigDict(extra="ignore")

    category: EmailCategory = EmailCategory.OTHER
    jobs: list[ExtractedJob] = Field(default_factory=list)


ANALYSIS_SYSTEM_PROMPT = """\
You classify emails for a job search assistant and extract job opportunities.

Categories (exactly one):
- job_alert: an email advertising one or more open job positions.
- application_confirmation: an acknowledgement that an application was received.
- interview_invitation: an invitation to interview or schedule a call.
- rejection: an employer declining an application.
- newsletter: a recurring digest or marketing email that is not a specific job alert.
- other: anything else.

Rules:
- Return jobs ONLY for job_alert emails. Every other category must return an
  empty jobs array.
- Extract only jobs explicitly described in the email. Never invent a job, a
  company, a location, a salary, or an application URL.
- application_url must be copied verbatim from the provided candidate links.
  If no suitable link is present, leave it null.
- title is required for a job. Omit a job that has no stated title.
- employment_type must be one of: full_time, part_time, contract,
  internship, temporary, apprenticeship, other. Use other only when the email
  does not state a type.
- description should summarize only what the email states about that role.
- An email may advertise several jobs; return each one separately.
"""


def _clean(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split()).strip()
    return text[:limit] or None


def _prompt_links(links: tuple[str, ...]) -> list[str]:
    """Return the links offered to the model within the prompt budget."""

    selected: list[str] = []
    used = 2  # JSON array brackets
    for link in links:
        if len(selected) >= _MAX_LINKS:
            break
        if len(link) > _MAX_LINK_CHARS:
            continue
        cost = len(json.dumps(link, ensure_ascii=False)) + (2 if selected else 0)
        if used + cost > _MAX_LINKS_CHARS:
            continue
        selected.append(link)
        used += cost
    return selected


def looks_job_related(subject: str, body: str) -> bool:
    """Cheap pre-filter before spending an AI call.

    Gmail's search query already narrows the mailbox; this catches obvious
    false positives such as an unrelated newsletter that mentions "careers".
    """

    haystack = f"{subject}\n{body[:2000]}".casefold()
    return any(
        keyword in haystack
        for keyword in (
            "job",
            "hiring",
            "recruit",
            "vacanc",
            "career",
            "position",
            "opening",
            "application",
            "interview",
            "opportunit",
        )
    )


def analyze_email(email: GmailMessage, ai: Any = ai_client) -> EmailAnalysis:
    """Classify one email and extract any advertised jobs."""

    prompt = (
        "Classify this email and extract job opportunities.\n\n"
        f"Subject: {email.subject}\n"
        f"From: {email.sender}\n\n"
        f"Body:\n{email.body[:_MAX_BODY_CHARS]}\n\n"
        f"Candidate links (copy application_url verbatim from here):\n"
        f"{json.dumps(_prompt_links(email.links), ensure_ascii=False, separators=(',', ':'))}"
    )

    analysis = ai.generate_structured(
        prompt,
        EmailAnalysis,
        system=ANALYSIS_SYSTEM_PROMPT,
        temperature=0.0,
    )

    if analysis.category is not EmailCategory.JOB_ALERT:
        return EmailAnalysis(category=analysis.category, jobs=[])
    return analysis


def _validated_url(value: str | None, links: tuple[str, ...]) -> str | None:
    """Return ``value`` only when it is a real URL present in the email."""

    candidate = (value or "").strip()
    if not candidate:
        return None
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    allowed = {link.casefold() for link in links}
    return candidate if candidate.casefold() in allowed else None


def to_normalized_jobs(email: GmailMessage, analysis: EmailAnalysis) -> list[NormalizedJob]:
    """Convert validated extraction output into the shared job schema."""

    if analysis.category is not EmailCategory.JOB_ALERT:
        return []

    jobs: list[NormalizedJob] = []
    seen: set[tuple[str, str]] = set()
    links = tuple(_prompt_links(email.links))
    for index, item in enumerate(analysis.jobs[:_MAX_JOBS_PER_EMAIL]):
        title = _clean(item.title, 500)
        application_url = _validated_url(item.application_url, links)
        if not title or not application_url:
            # Missing title or an unverifiable URL: never fabricate one.
            continue
        key = (title.casefold(), application_url.casefold())
        if key in seen:
            continue
        seen.add(key)

        try:
            jobs.append(
                NormalizedJob(
                    provider=PROVIDER_NAME,
                    # Message-scoped id: stable across re-syncs and unique for
                    # multiple jobs inside one email.
                    external_id=f"{email.id}:{index}",
                    title=title,
                    company=_clean(item.company, 300),
                    location=_clean(item.location, 300),
                    description=_clean(item.description, 20_000),
                    employment_type=map_employment_type(item.employment_type),
                    application_url=application_url,
                    posted_at=email.received_at,
                    raw={
                        "message_id": email.id,
                        "thread_id": email.thread_id,
                        "subject": email.subject,
                        "sender": email.sender,
                        "category": analysis.category.value,
                    },
                )
            )
        except ValidationError:
            logger.warning("Dropping un-normalizable job from Gmail message %s", email.id)

    return jobs
