"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { useAuth } from "../../lib/auth/context";
import { apiRequest } from "../../lib/api/client";
import { NAV_ITEMS, SidebarContent } from "../../components/dashboard/sidebar";
import { Topbar } from "../../components/dashboard/topbar";
import { BrandMark } from "../../components/ui/brand-mark";

export default function DashboardLayoutClient({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const { user, logout, isLoading, isAuthenticated } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Route guard for the whole group. The token is in sessionStorage, which
  // middleware cannot read, so protection has to happen here on the client.
  useEffect(() => {
    if (!isLoading && !isAuthenticated) router.replace("/login");
  }, [isLoading, isAuthenticated, router]);

  useEffect(() => {
    if (!drawerOpen) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setDrawerOpen(false);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drawerOpen]);

  const segments = pathname.split("/").filter(Boolean);
  // On /jobs/[id], show the job title instead of the raw UUID in the breadcrumb.
  const jobId = segments[0] === "jobs" && segments.length === 2 ? segments[1] : null;
  const [jobTitle, setJobTitle] = useState<{ id: string; title: string } | null>(null);

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    apiRequest<{ title: string }>(`/api/v1/jobs/${jobId}`, { method: "GET" })
      .then((job) => {
        if (!cancelled) setJobTitle({ id: jobId, title: job.title });
      })
      .catch(() => {
        // fall back to "Job details"
      });
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  const currentJobTitle = jobTitle && jobTitle.id === jobId ? jobTitle.title : null;

  const breadcrumbs = [
    { label: "Workspace", href: segments.length > 1 ? "/overview" : undefined },
    ...segments.map((segment, index) => {
      const href = "/" + segments.slice(0, index + 1).join("/");
      const label =
        jobId && index === segments.length - 1
          ? (currentJobTitle ?? "Job details")
          : (NAV_ITEMS.find((item) => item.href === href)?.label ?? segment);
      return {
        label,
        href: index === segments.length - 1 ? undefined : href,
      };
    }),
  ];

  async function handleLogout() {
    await logout();
    router.push("/login");
  }

  if (isLoading || !isAuthenticated) {
    return (
      <div className="auth-ambient flex flex-1 items-center justify-center p-8">
        <div className="flex flex-col items-center gap-3.5 text-center">
          <BrandMark className="h-10 w-10" />
          <p className="text-xs font-medium text-slate-800">
            {isLoading ? "Loading workspace…" : "Redirecting to sign in…"}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-1 bg-background">
      {/* Desktop persistent navigation rail */}
      <aside className="hidden w-[252px] shrink-0 border-r border-slate-200 bg-slate-50 md:sticky md:top-0 md:block md:h-screen">
        <SidebarContent pathname={pathname} />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar
          breadcrumbs={breadcrumbs}
          userName={user?.name}
          onOpenNav={() => setDrawerOpen(true)}
          onLogout={handleLogout}
        />

        <main className="flex-1 px-4 py-6 sm:px-6 md:px-8 md:py-8">
          <div key={pathname} className="page-enter">
            {children}
          </div>
        </main>
      </div>

      {/* Mobile navigation drawer */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-50 md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Workspace navigation"
        >
          <div
            className="absolute inset-0 bg-slate-950/40 backdrop-blur-xs"
            onClick={() => setDrawerOpen(false)}
            aria-hidden="true"
          />
          <div className="relative flex h-full w-72 flex-col border-r border-slate-200 bg-white shadow-2xl">
            <button
              type="button"
              onClick={() => setDrawerOpen(false)}
              aria-label="Close navigation"
              className="absolute top-3.5 right-3.5 z-10 inline-flex h-11 w-11 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-800 transition-colors hover:bg-slate-50 hover:text-black"
            >
              <X size={16} aria-hidden="true" />
            </button>
            <SidebarContent pathname={pathname} onNavigate={() => setDrawerOpen(false)} />
          </div>
        </div>
      )}
    </div>
  );
}
