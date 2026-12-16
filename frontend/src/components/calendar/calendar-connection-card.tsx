"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, CalendarDays, CheckCircle2, Loader2, Unplug } from "lucide-react";
import { ApiError, apiRequest } from "../../lib/api/client";
import type { CalendarConnectionStatus } from "./types";

function formatDate(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

export function CalendarConnectionCard() {
  const [status, setStatus] = useState<CalendarConnectionStatus | null>(null);
  const [statusError, setStatusError] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const router = useRouter();
  const searchParams = useSearchParams();

  const load = useCallback(async () => {
    try {
      setStatus(
        await apiRequest<CalendarConnectionStatus>("/api/v1/calendar/status", { method: "GET" }),
      );
      setStatusError(false);
    } catch {
      setStatusError(true);
    }
  }, []);

  useEffect(() => {
    queueMicrotask(() => load());
  }, [load]);

  // Google redirects back through the callback with ?calendar=…
  useEffect(() => {
    const result = searchParams.get("calendar");
    if (!result) return;
    queueMicrotask(() => {
      if (result === "connected") {
        setNotice("Google Calendar connected.");
        load();
      } else if (result === "error") {
        setActionError("Google authorization was unsuccessful. Please try again.");
      }
    });
    const params = new URLSearchParams(searchParams.toString());
    params.delete("calendar");
    const query = params.toString();
    router.replace(query ? `/settings?${query}` : "/settings", { scroll: false });
  }, [searchParams, router, load]);

  async function connect() {
    setConnecting(true);
    setActionError(null);
    setNotice(null);
    try {
      const data = await apiRequest<{ authorization_url: string }>("/api/v1/calendar/connect", {
        method: "GET",
      });
      window.location.assign(data.authorization_url);
    } catch (error) {
      setActionError(errorMessage(error, "Couldn't start the Google Calendar connection."));
      setConnecting(false);
    }
  }

  async function disconnect() {
    if (
      !window.confirm(
        "Disconnect Google Calendar? Upcoming events stay in Northline, but new ones won't be added to your calendar.",
      )
    ) {
      return;
    }
    setDisconnecting(true);
    setActionError(null);
    setNotice(null);
    try {
      await apiRequest<null>("/api/v1/calendar/connection", { method: "DELETE" });
      setStatus({ connected: false, scope: null, connected_at: null, revoked_at: null });
      setNotice("Google Calendar disconnected.");
    } catch (error) {
      setActionError(errorMessage(error, "Couldn't disconnect Google Calendar."));
    } finally {
      setDisconnecting(false);
    }
  }

  const busy = connecting || disconnecting;

  return (
    <section aria-labelledby="calendar-heading" className="card-elevated flex flex-col p-4 md:p-5">
      <div className="flex items-center gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-teal-700">
          <CalendarDays size={16} aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 id="calendar-heading" className="text-sm font-semibold tracking-tight text-black">
            Google Calendar
          </h2>
          <p className="truncate text-xs text-slate-600">Interviews and follow-up reminders</p>
        </div>
        {status !== null && (
          <span
            className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${
              status.connected
                ? "border-teal-200 bg-teal-50 text-teal-800"
                : status.revoked_at
                  ? "border-amber-200 bg-amber-50 text-amber-800"
                  : "border-slate-200 bg-slate-50 text-slate-700"
            }`}
          >
            {status.connected ? "Connected" : status.revoked_at ? "Reconnect" : "Not connected"}
          </span>
        )}
      </div>

      {statusError && (
        <div className="mt-3 flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2">
          <p className="flex items-center gap-2 text-xs text-red-800">
            <AlertCircle size={14} className="shrink-0 text-red-600" aria-hidden="true" />
            Couldn&apos;t load your calendar connection.
          </p>
          <button
            type="button"
            onClick={load}
            className="min-h-8 shrink-0 rounded-lg border border-red-300 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-100"
          >
            Retry
          </button>
        </div>
      )}

      {!statusError && status === null && (
        <div className="mt-4 flex flex-col gap-2">
          <div className="h-8 w-40 animate-pulse rounded-lg bg-slate-100" />
          <div className="h-8 w-28 animate-pulse rounded-lg bg-slate-100" />
        </div>
      )}

      {!statusError && status !== null && (
        <div className="mt-4 flex flex-1 flex-col">
          <p className="text-xs text-slate-600">
            {status.connected
              ? `Connected ${formatDate(status.connected_at)}. Events are only written when you add them.`
              : status.revoked_at
                ? `Google revoked access on ${formatDate(status.revoked_at)}. Reconnect to keep scheduling.`
                : "Not connected. Connect Google Calendar to schedule interviews and reminders."}
          </p>

          <div className="mt-auto flex flex-wrap items-center gap-2 pt-3">
            {!status.connected && (
              <button
                type="button"
                onClick={connect}
                disabled={busy}
                className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg bg-teal-700 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {connecting ? (
                  <Loader2 size={13} className="animate-spin" aria-hidden="true" />
                ) : (
                  <CalendarDays size={13} aria-hidden="true" />
                )}
                {connecting
                  ? "Redirecting…"
                  : status.revoked_at
                    ? "Reconnect Calendar"
                    : "Connect Calendar"}
              </button>
            )}

            {(status.connected || status.revoked_at) && (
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
  );
}
