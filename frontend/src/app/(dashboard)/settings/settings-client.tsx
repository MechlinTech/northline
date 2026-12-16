"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  Mail,
  RefreshCw,
  Unplug,
} from "lucide-react";
import { ApiError, apiRequest } from "../../../lib/api/client";
import { CalendarConnectionCard } from "../../../components/calendar/calendar-connection-card";

interface GmailConnectionStatus {
  connected: boolean;
  scope: string | null;
  connected_at: string | null;
  revoked_at: string | null;
}

type SyncStatus = "PENDING" | "PROCESSING" | "COMPLETED" | "FAILED";

interface GmailSyncRun {
  id: string;
  status: SyncStatus;
  messages_found: number;
  messages_processed: number;
  jobs_extracted: number;
  jobs_stored: number;
  matches_created: number;
  error: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

interface GmailSyncStatusResponse {
  last_run: GmailSyncRun | null;
}

const RUN_STATUS_STYLES: Record<SyncStatus, { textClass: string }> = {
  COMPLETED: { textClass: "text-teal-700" },
  FAILED: { textClass: "text-red-700" },
  PROCESSING: { textClass: "text-amber-700" },
  PENDING: { textClass: "text-slate-700" },
};

const ACTIVE_STATUSES = new Set<SyncStatus>(["PENDING", "PROCESSING"]);

function formatDate(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

export default function SettingsClient() {
  const [connection, setConnection] = useState<GmailConnectionStatus | null>(null);
  const [lastRun, setLastRun] = useState<GmailSyncRun | null>(null);
  const [statusError, setStatusError] = useState(false);
  const [syncError, setSyncError] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const router = useRouter();
  const searchParams = useSearchParams();

  useEffect(() => {
    let cancelled = false;
    Promise.allSettled([
      apiRequest<GmailConnectionStatus>("/api/v1/gmail/status", { method: "GET" }),
      apiRequest<GmailSyncStatusResponse>("/api/v1/gmail/sync/status", { method: "GET" }),
    ]).then(([statusResult, syncResult]) => {
      if (cancelled) return;
      if (statusResult.status === "fulfilled") {
        setConnection(statusResult.value);
      } else {
        setStatusError(true);
      }
      if (syncResult.status === "fulfilled") {
        setLastRun(syncResult.value.last_run);
      } else {
        setSyncError(true);
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const loadConnection = useCallback(async () => {
    try {
      setConnection(await apiRequest<GmailConnectionStatus>("/api/v1/gmail/status", {
        method: "GET",
      }));
      setStatusError(false);
    } catch {
      setStatusError(true);
    }
  }, []);

  const loadSync = useCallback(async () => {
    try {
      const data = await apiRequest<GmailSyncStatusResponse>("/api/v1/gmail/sync/status", {
        method: "GET",
      });
      setLastRun(data.last_run);
      setSyncError(false);
    } catch {
      setSyncError(true);
    }
  }, []);

  useEffect(() => {
    const gmail = searchParams.get("gmail");
    if (!gmail) return;
    queueMicrotask(() => {
      if (gmail === "connected") {
        setNotice("Gmail connected successfully.");
        loadConnection();
      } else if (gmail === "error") {
        setActionError("Google authorization was unsuccessful. Please try again.");
      }
    });
    if (gmail === "connected" || gmail === "error") {
      const params = new URLSearchParams(searchParams.toString());
      params.delete("gmail");
      const query = params.toString();
      router.replace(query ? `/settings?${query}` : "/settings", { scroll: false });
    }
  }, [searchParams, router, loadConnection]);

  const active = lastRun !== null && ACTIVE_STATUSES.has(lastRun.status);

  // While a run is queued or processing, follow it until it settles.
  useEffect(() => {
    if (!active) return;
    const id = setInterval(async () => {
      try {
        const data = await apiRequest<GmailSyncStatusResponse>("/api/v1/gmail/sync/status", {
          method: "GET",
        });
        setLastRun(data.last_run);
        setSyncError(false);
      } catch {
        // Keep polling; the run row in PostgreSQL is the source of truth.
      }
    }, 3000);
    return () => clearInterval(id);
  }, [active]);

  async function connect() {
    setConnecting(true);
    setActionError(null);
    setNotice(null);
    try {
      const data = await apiRequest<{ authorization_url: string }>("/api/v1/gmail/connect", {
        method: "GET",
      });
      window.location.assign(data.authorization_url);
    } catch (error) {
      setActionError(errorMessage(error, "Couldn't start the Gmail connection."));
      setConnecting(false);
    }
  }

  async function syncNow() {
    setSyncing(true);
    setActionError(null);
    setNotice(null);
    try {
      const run = await apiRequest<GmailSyncRun>("/api/v1/gmail/sync", { method: "POST" });
      setLastRun(run);
      setSyncError(false);
      setNotice("Sync started. New job emails will be processed in the background.");
    } catch (error) {
      setActionError(errorMessage(error, "Couldn't start a Gmail sync."));
    } finally {
      setSyncing(false);
    }
  }

  async function disconnect() {
    setDisconnecting(true);
    setActionError(null);
    setNotice(null);
    try {
      await apiRequest<null>("/api/v1/gmail/connection", { method: "DELETE" });
      setConnection({ connected: false, scope: null, connected_at: null, revoked_at: null });
      setNotice("Gmail disconnected. Northline no longer has access to your mailbox.");
    } catch (error) {
      setActionError(errorMessage(error, "Couldn't disconnect Gmail."));
    } finally {
      setDisconnecting(false);
    }
  }

  const busy = connecting || syncing || disconnecting;

  return (
    <div className="flex w-full flex-col gap-5">
      <header>
        <h1 className="text-2xl leading-tight font-semibold tracking-tight text-black sm:text-3xl">
          Settings
        </h1>
        <p className="mt-1 text-sm text-slate-800">
          Connect your job sources and control how Northline imports opportunities.
        </p>
      </header>

      <div className="grid gap-4 md:grid-cols-2">
        <section
          aria-labelledby="gmail-heading"
          className="card-elevated flex flex-col p-4 md:p-5"
        >
          <div className="flex items-center gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-teal-700">
              <Mail size={16} aria-hidden="true" />
            </span>
            <div className="min-w-0 flex-1">
              <h2 id="gmail-heading" className="text-sm font-semibold tracking-tight text-black">
                Gmail
              </h2>
              <p className="truncate text-xs text-slate-600">
                Job alerts and application email, read-only
              </p>
            </div>
            {connection !== null && (
              <span
                className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                  connection.connected
                    ? "border-teal-200 bg-teal-50 text-teal-800"
                    : connection.revoked_at
                      ? "border-amber-200 bg-amber-50 text-amber-800"
                      : "border-slate-200 bg-slate-50 text-slate-700"
                }`}
              >
                {connection.connected
                  ? "Connected"
                  : connection.revoked_at
                    ? "Reconnect"
                    : "Not connected"}
              </span>
            )}
          </div>

          {statusError && (
            <div className="mt-3 flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2">
              <p className="flex items-center gap-2 text-xs text-red-800">
                <AlertCircle size={14} className="shrink-0 text-red-600" aria-hidden="true" />
                Couldn&apos;t load your Gmail connection.
              </p>
              <button
                type="button"
                onClick={loadConnection}
                className="min-h-8 shrink-0 rounded-lg border border-red-300 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-100"
              >
                Retry
              </button>
            </div>
          )}

          {!statusError && connection === null && (
            <div className="mt-4 flex flex-col gap-2">
              <div className="h-8 w-40 animate-pulse rounded-lg bg-slate-100" />
              <div className="h-8 w-28 animate-pulse rounded-lg bg-slate-100" />
            </div>
          )}

          {!statusError && connection !== null && (
            <div className="mt-4 flex flex-1 flex-col">
              <p className="text-xs text-slate-600">
                {connection.connected
                  ? `Connected ${formatDate(connection.connected_at)}. Northline only reads the last 30 days of job-related email.`
                  : connection.revoked_at
                    ? `Google revoked access on ${formatDate(connection.revoked_at)}. Reconnect to resume importing.`
                    : "Not connected. Connect Gmail to import job emails."}
              </p>

              <div className="mt-auto flex flex-wrap items-center gap-2 pt-3">
                {!connection.connected && (
                  <button
                    type="button"
                    onClick={connect}
                    disabled={busy}
                    className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg bg-teal-700 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {connecting ? (
                      <Loader2 size={13} className="animate-spin" aria-hidden="true" />
                    ) : (
                      <Mail size={13} aria-hidden="true" />
                    )}
                    {connecting
                      ? "Redirecting…"
                      : connection.revoked_at
                        ? "Reconnect Gmail"
                        : "Connect Gmail"}
                  </button>
                )}

                {connection.connected && (
                  <button
                    type="button"
                    onClick={syncNow}
                    disabled={busy || active}
                    className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-black transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {syncing || active ? (
                      <Loader2 size={13} className="animate-spin" aria-hidden="true" />
                    ) : (
                      <RefreshCw size={13} aria-hidden="true" />
                    )}
                    {active ? "Syncing…" : syncing ? "Starting…" : "Sync now"}
                  </button>
                )}

                {(connection.connected || connection.revoked_at) && (
                  <button
                    type="button"
                    onClick={disconnect}
                    disabled={busy}
                    className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 transition-colors hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {disconnecting ? (
                      <Loader2 size={13} className="animate-spin" aria-hidden="true" />
                    ) : (
                      <Unplug size={13} aria-hidden="true" />
                    )}
                    Disconnect
                  </button>
                )}
              </div>

              {notice && (
                <p
                  role="status"
                  className="mt-3 flex items-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs text-teal-800"
                >
                  <CheckCircle2 size={13} className="shrink-0" aria-hidden="true" />
                  {notice}
                </p>
              )}

              {actionError && (
                <p
                  role="alert"
                  className="mt-3 flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                >
                  <AlertCircle size={13} className="shrink-0" aria-hidden="true" />
                  {actionError}
                </p>
              )}
            </div>
          )}
        </section>

        <CalendarConnectionCard />
      </div>

      <section aria-labelledby="gmail-sync-heading" className="card-elevated p-4 md:p-5">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5">
          <div className="flex items-center gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-700">
              <RefreshCw size={16} aria-hidden="true" />
            </span>
            <div>
              <h2
                id="gmail-sync-heading"
                className="text-sm font-semibold tracking-tight text-black"
              >
                Email job sync
              </h2>
              <p className="text-xs text-slate-600">
                Reads new job email, extracts real listings, and scores them against your resume.
              </p>
            </div>
          </div>

          {lastRun && (
            <span
              className={`shrink-0 text-xs font-medium ${
                RUN_STATUS_STYLES[lastRun.status].textClass
              }`}
            >
              {lastRun.status}
            </span>
          )}
        </div>

        {syncError && (
          <div className="mt-3 flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2">
            <p className="flex items-center gap-2 text-xs text-red-800">
              <AlertCircle size={14} className="shrink-0 text-red-600" aria-hidden="true" />
              Couldn&apos;t load the latest sync status.
            </p>
            <button
              type="button"
              onClick={loadSync}
              className="min-h-8 shrink-0 rounded-lg border border-red-300 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-100"
            >
              Retry
            </button>
          </div>
        )}

        {!syncError && lastRun === null && (
          <p className="mt-3 text-xs text-slate-600">
            No syncs yet. Connect Gmail, then run a sync to import job emails.
          </p>
        )}

        {!syncError && lastRun && (
          <div className="mt-3 border-t border-slate-100 pt-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
              <span>Started {formatDate(lastRun.started_at ?? lastRun.created_at)}</span>
              <span>
                {lastRun.completed_at
                  ? `Finished ${formatDate(lastRun.completed_at)}`
                  : "In progress"}
              </span>
            </div>

            <dl className="mt-2.5 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div>
                <dt className="text-[11px] text-slate-600">Emails processed</dt>
                <dd className="mt-0.5 font-mono text-sm text-black">
                  {lastRun.messages_processed}
                  <span className="text-xs text-slate-500"> / {lastRun.messages_found}</span>
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-slate-600">Jobs extracted</dt>
                <dd className="mt-0.5 font-mono text-sm text-black">{lastRun.jobs_extracted}</dd>
              </div>
              <div>
                <dt className="text-[11px] text-slate-600">Jobs stored</dt>
                <dd className="mt-0.5 font-mono text-sm text-black">{lastRun.jobs_stored}</dd>
              </div>
              <div>
                <dt className="text-[11px] text-slate-600">Matches created</dt>
                <dd className="mt-0.5 font-mono text-sm text-black">{lastRun.matches_created}</dd>
              </div>
            </dl>

            {lastRun.error && <p className="mt-2 text-xs text-red-700">{lastRun.error}</p>}
          </div>
        )}
      </section>
    </div>
  );
}
