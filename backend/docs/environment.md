# Environment Variables

All configuration is driven by environment variables (`.env` locally, platform
secrets in production). The app uses `pydantic-settings` to load values from
`.env` with precedence: OS env > `.env` > defaults in `app/core/config.py`.

**Never commit `.env` files.** `backend/.env.example` is the committed template;
copy it to `.env` (or paste its keys into your platform's secret manager —
Render env group, Vercel, Fly, etc.).

## Required Variables

These must be set; the app will fail to start or behave incorrectly without them.

| Variable | Description | Example / Notes |
|----------|-------------|-----------------|
| `DATABASE_URL` | PostgreSQL connection string. Supports Supabase pooler, Neon, local. `postgresql://`, `postgres://` and `postgresql+psycopg://` are all accepted (normalized at startup). | `postgresql+psycopg://user:pass@host:6543/postgres` |
| `REDIS_URL` | Redis broker + results URL. Credentials via env; do not hardcode. | `rediss://default:pass@host:6379/0` |
| `GROQ_API_KEY` | Groq API key (primary LLM). | `gsk_...` |
| `JWT_SECRET_KEY` | HS256 signing key for JWTs. Generate: `openssl rand -hex 32`. | 64 hex chars |
| `TOKEN_ENCRYPTION_KEY` | Fernet key for encrypting Google refresh tokens at rest. | 44-char url-safe base64 |
| `GMAIL_CLIENT_ID` | Google OAuth 2.0 client ID (Web application type). | `123-abc.apps.googleusercontent.com` |
| `GMAIL_CLIENT_SECRET` | Google OAuth 2.0 client secret. | `GOCSPX-...` |
| `GMAIL_REDIRECT_URI` | OAuth callback URI. **Must match Google Cloud Console exactly.** The calendar callback is derived from this value. | `https://api.yourapp.com/api/v1/gmail/callback` |
| `FRONTEND_URL` | Frontend origin that OAuth callbacks redirect to. | `https://app.yourapp.com` |
| `CORS_ORIGINS` | JSON array of allowed frontend origins. | `["https://app.yourapp.com"]` |
| `SUPABASE_URL` | Supabase project URL. | `https://xxx.supabase.co` |
| `SUPABASE_PUBLISHABLE_KEY` | Supabase anon/publishable key. (`SUPABASE_ANON_KEY` also accepted.) | `eyJ...` |
| `SUPABASE_SECRET_KEY` | Supabase service-role/secret key. **Server only.** (`SUPABASE_SERVICE_ROLE_KEY` also accepted.) | `eyJ...` |

## Optional / Tuning Variables

These have sensible defaults but can be overridden.

| Variable | Default | Description |
|----------|---------|-------------|
| `APP_NAME` | `"NorthLine"` | App display name |
| `APP_VERSION` | `"1.0.0"` | Version string |
| `DEBUG` | `False` | Enable debug mode |
| `HOST` | `"0.0.0.0"` | Server bind host |
| `PORT` | `8000` | Server port (Render injects `$PORT`) |
| `DATABASE_POOL_SIZE` | `10` | psycopg pool min size |
| `DATABASE_MAX_OVERFLOW` | `20` | psycopg pool max_waiting |
| `OPENAI_API_KEY` | — | Optional: reserved for OpenAI embeddings |
| `OPENAI_EMBEDDING_MODEL` | `"text-embedding-3-small"` | Embedding model |
| `GROQ_MODEL` | `"openai/gpt-oss-120b"` | Groq model name |
| `GROQ_TIMEOUT_SECONDS` | `30.0` | Request timeout |
| `GROQ_MAX_RETRIES` | `2` | Retry attempts |
| `GROQ_RETRY_BACKOFF_SECONDS` | `1.0` | Retry backoff base |
| `JWT_ALGORITHM` | `"HS256"` | JWT algorithm |
| `JWT_EXPIRE_MINUTES` | `60` | Token TTL |
| `DISCOVERY_MAX_QUERIES` | `4` | Max AI queries per discovery run |
| `DISCOVERY_MAX_PAGES` | `3` | Max provider pages per query |
| `DISCOVERY_MAX_JOBS_PER_PROVIDER` | `60` | Max jobs per provider per run |
| `DISCOVERY_MAX_ATTEMPTS` | `3` | Run-level attempt budget |
| `MATCHING_BATCH_SIZE` | `20` | Match batch size |
| `GMAIL_SYNC_DAYS` | `30` | Lookback window per sync |
| `GMAIL_SYNC_MAX_MESSAGES` | `100` | Max messages processed per sync |
| `GMAIL_SYNC_MAX_PAGES` | `5` | Max Gmail API pages per sync |
| `GMAIL_SYNC_MAX_ATTEMPTS` | `3` | Sync run attempt budget |

## Local Development

```bash
cd backend
cp .env.example .env
# edit .env
```

Minimum required for local dev:

```env
DATABASE_URL=postgresql+psycopg://user:pass@host:6543/postgres
REDIS_URL=redis://localhost:6379/0
GROQ_API_KEY=gsk_...
JWT_SECRET_KEY=your-local-secret-change-in-production
TOKEN_ENCRYPTION_KEY=your-fernet-key
GMAIL_CLIENT_ID=your-google-client-id
GMAIL_CLIENT_SECRET=your-google-client-secret
GMAIL_REDIRECT_URI=http://localhost:8000/api/v1/gmail/callback
FRONTEND_URL=http://localhost:3000
CORS_ORIGINS='["http://localhost:3000"]'
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_PUBLISHABLE_KEY=your-publishable-key
SUPABASE_SECRET_KEY=your-secret-key
```

## Docker / Production

The Docker image reads the same variables (`--env-file .env` or platform
secrets). See [deployment.md](deployment.md) for Compose, Render blueprint and
generic Docker commands.

## Production Checklist

- [ ] All required variables set in platform secrets (same values for API, worker and beat)
- [ ] `GMAIL_REDIRECT_URI` matches Google Cloud Console exactly; the calendar `/api/v1/calendar/callback` URI is registered too
- [ ] `CORS_ORIGINS` is the exact frontend origin (no trailing slash)
- [ ] `FRONTEND_URL` is the frontend origin
- [ ] `DATABASE_URL` uses the managed pooler if available (e.g. Supabase `...pooler.supabase.com:6543`)
- [ ] `REDIS_URL` uses TLS (`rediss://`) for managed Redis (Render, Upstash, etc.)
- [ ] `JWT_SECRET_KEY` is 64+ random hex chars, unique per environment
- [ ] `TOKEN_ENCRYPTION_KEY` is a valid Fernet key (32 url-safe base64 bytes)
- [ ] `SUPABASE_SECRET_KEY` is never exposed to the frontend
- [ ] `.env` is in `.gitignore` and `.dockerignore` (both are by default)

## Generating Keys

```bash
# JWT secret (64 hex chars)
openssl rand -hex 32

# Fernet token encryption key
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

## Notes

- `DATABASE_URL` is normalized at startup: `postgres://` and
  `postgresql+psycopg://` both become `postgresql://` for psycopg.
- All timestamps are UTC; `TIMESTAMPTZ` columns in PostgreSQL.
- `CORS_ORIGINS` is a JSON-encoded array string parsed as `list[str]`.
- The Google OAuth `state` is a short-lived JWT signed with `JWT_SECRET_KEY`.
- Rotating `TOKEN_ENCRYPTION_KEY` invalidates stored Gmail/Calendar refresh
  tokens — users must reconnect.
