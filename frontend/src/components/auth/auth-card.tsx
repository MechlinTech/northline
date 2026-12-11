"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, Lock } from "lucide-react";
import { ApiError } from "../../lib/api/client";
import { useAuth } from "../../lib/auth/context";
import { AuthToggle, type AuthMode } from "./auth-toggle";
import { AuthForm } from "./auth-form";

export function AuthCard({ initialMode }: { initialMode: AuthMode }) {
  const { login, register, isLoading, isAuthenticated } = useAuth();
  const router = useRouter();
  const [mode, setMode] = useState<AuthMode>(initialMode);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [signupNotice, setSignupNotice] = useState<string | null>(null);
  const redirectRef = useRef<number | undefined>(undefined);

  // Already signed in (e.g. restored token) — skip the form. Suppressed while
  // the post-login success message is showing; its timeout navigates instead.
  useEffect(() => {
    if (!isLoading && isAuthenticated && !success) router.replace("/overview");
  }, [isLoading, isAuthenticated, success, router]);

  useEffect(() => {
    if (!isAuthenticated) queueMicrotask(() => setSuccess(null));
  }, [isAuthenticated]);

  // Auto-dismiss the signup snackbar.
  useEffect(() => {
    if (!signupNotice) return;
    const id = window.setTimeout(() => setSignupNotice(null), 4000);
    return () => window.clearTimeout(id);
  }, [signupNotice]);

  useEffect(
    () => () => {
      if (redirectRef.current) window.clearTimeout(redirectRef.current);
    },
    [],
  );

  function switchMode(next: AuthMode) {
    if (next !== mode) {
      if (redirectRef.current) window.clearTimeout(redirectRef.current);
      setMode(next);
      setError(null);
      setSuccess(null);
    }
  }

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const email = String(data.get("email") ?? "");
    const password = String(data.get("password") ?? "");

    if (mode === "signup") {
      const name = String(data.get("name") ?? "");
      const confirm = String(data.get("confirm") ?? "");
      if (password !== confirm) {
        setError("Passwords do not match.");
        return;
      }
      setError(null);
      setSubmitting(true);
      try {
        await register(name, email, password);
        setSubmitting(false);
        setSignupNotice("Account created successfully! Proceed to login.");
        setMode("login");
        redirectRef.current = window.setTimeout(() => router.replace("/login"), 1200);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
        setSubmitting(false);
      }
      return;
    }

    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
      setSubmitting(false);
      setSuccess("Signed in — redirecting to your workspace…");
      redirectRef.current = window.setTimeout(() => router.push("/overview"), 900);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      setSubmitting(false);
    }
  }

  return (
    <>
      {signupNotice && (
        <div
          role="status"
          className="mb-4 flex items-center gap-2 rounded-xl border border-teal-200 bg-teal-50 px-3.5 py-2.5 text-xs text-teal-800 sm:w-[430px]"
        >
          <CheckCircle2 size={15} className="shrink-0 text-teal-600" aria-hidden="true" />
          <span>{signupNotice}</span>
        </div>
      )}
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl shadow-slate-900/5">
      <div className="p-7 sm:p-8">
        <div>
          <h2 className="text-2xl leading-tight font-semibold tracking-tight text-black">
            {mode === "login" ? "Welcome back" : "Create your account"}
          </h2>
          <p className="mt-1.5 text-sm text-slate-800">
            {mode === "login"
              ? "Sign in to access your resume dossiers and matches."
              : "Set up your Northline workspace in seconds."}
          </p>
        </div>

        <div className="mt-6">
          <AuthToggle mode={mode} onChange={switchMode} />
        </div>

        <AuthForm
          mode={mode}
          error={error}
          success={success}
          submitting={submitting}
          onSubmit={handleSubmit}
        />
      </div>

      <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/70 px-7 py-3 text-xs text-slate-800 sm:px-8">
        <span className="inline-flex items-center gap-1.5">
          <Lock size={12} className="text-teal-700" aria-hidden="true" />
          Encrypted session
        </span>
        <span className="font-medium text-slate-700">Northline</span>
      </div>
      </div>
    </>
  );
}
