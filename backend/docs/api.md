# API Reference

NorthLine backend exposes a FastAPI JSON API under `/api/v1`. All endpoints
require authentication via a Bearer JWT token (except auth, health, and Gmail
public routes). Responses use snake_case field names matching Pydantic models.

## Base URL

```
http://localhost:8000/api/v1
```

## Authentication

Most endpoints require a valid JWT access token passed in the `Authorization:
Bearer <token>` header. The token is issued by `POST /auth/login` or `POST
/auth/register`. The `require_auth` dependency extracts the `user_id` from the
token and injects it as a path/query parameter.

## Endpoints

### Auth

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/auth/register` | Register a new user |
| `POST` | `/auth/login` | Issue JWT access token |
| `GET` | `/auth/me` | Return current user info (requires token) |
| `POST` | `/auth/logout` | Semantic logout (stateless) |

### Resumes

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/resumes` | Upload resume (PDF/DOCX, max 10 MB) |
| `GET` | `/resumes` | List user's resumes |
| `GET` | `/resumes/{resume_id}` | Retrieve resume metadata |
| `POST` | `/resumes/{resume_id}/parse` | Manually trigger/retry parse |
| `GET` | `/resumes/{resume_id}/parsed` | Retrieve parse status + structured data |
| `PATCH` | `/resumes/{resume_id}` | Update resume description |
| `DELETE` | `/resumes/{resume_id}` | Delete resume (storage + DB) |
| `GET` | `/resumes/{resume_id}/download` | Stream the stored file (PDF/DOCX) |

### Jobs

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/jobs/discovery` | Start a discovery run for a resume |
| `GET` | `/jobs/discovery/{run_id}` | Get discovery run status |
| `GET` | `/jobs/recommended` | List recommended jobs (filtered optional) |
| `GET` | `/jobs/matches/{job_id}` | Get user's match for a job |
| `GET` | `/jobs/{job_id}` | Get job details + user's match |

### Gmail

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/gmail/connect` | Build Google OAuth consent URL |
| `GET` | `/gmail/callback` | OAuth redirect target (303) |
| `GET` | `/gmail/status` | Report Gmail connection status |
| `DELETE` | `/gmail/connection` | Revoke Gmail credentials |
| `POST` | `/gmail/sync` | Start Gmail sync run |
| `GET` | `/gmail/sync/status` | Get latest sync run status |

### Applications

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/applications` | List user's applications with optional status filter |
| `POST` | `/applications/jobs/{job_id}` | Save a job to tracking |
| `GET` | `/applications/jobs/{job_id}` | Get application record for a job |
| `GET` | `/applications/{application_id}` | Get one application record |
| `PATCH` | `/applications/{application_id}` | Update status, applied date, notes, URL |
| `DELETE` | `/applications/{application_id}` | Stop tracking an application |

### Stats

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/stats` | Return aggregate user counters |

## Schemas (selected)

- `EmploymentType` StrEnum: `full_time`, `part_time`, `contract`, `internship`,
  `temporary`, `apprenticeship`, `other`
- `ParseStatus` StrEnum: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`
- `DiscoveryStatus` StrEnum: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`
- `GmailSyncStatus` StrEnum: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`
- `ApplicationStatus` StrEnum: `SAVED`, `APPLIED`, `INTERVIEW`, `REJECTED`,
  `OFFER`
- Models: `ResumeResponse`, `ParsedResumeResponse`, `JobResponse`,
  `JobMatchResponse`, `RecommendedJobsResponse`, `ApplicationResponse`,
  `ApplicationListResponse`, `UserStatsResponse`, `GmailConnectionStatus`,
  `GmailConnectResponse`, `GmailSyncRunResponse`, `GmailSyncStatusResponse`

## Error Handling

- `400` — Bad request (validation, file type, empty payload)
- `401` — Missing/invalid JWT token
- `403` — Authorization failure (user not owner)
- `404` — Resource not found (wrong user_id, invalid UUID)
- `409` — Conflict (duplicate save, parse in progress)
- `422` — Validation error (Pydantic)
- `500` — Internal server error
- `502` — Bad gateway (upstream service failure)
- `503` — Service unavailable (Groq/Gmail/OAuth misconfigured)

All error responses include a `detail` string field describing the problem.

## API Versioning

The API is versioned as `/api/v1/`. Future breaking changes will increment
the major version; minor/patch releases add new endpoints without removing
existing ones.