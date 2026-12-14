"use client";

import Link from "next/link";
import { ChevronRight, LogOut, Menu } from "lucide-react";

export interface Crumb {
  label: string;
  href?: string;
}

function getInitials(name: string | undefined): string {
  if (!name) return "–";
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}

export function Topbar({
  breadcrumbs,
  userName,
  onOpenNav,
  onLogout,
}: {
  breadcrumbs: Crumb[];
  userName?: string;
  onOpenNav: () => void;
  onLogout: () => void;
}) {
  return (
    <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-slate-200/80 bg-white/80 px-4 backdrop-blur-md md:px-8">
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          onClick={onOpenNav}
          aria-label="Open navigation"
          className="inline-flex h-11 w-11 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-700 transition-colors duration-150 hover:bg-slate-50 hover:text-black md:hidden"
        >
          <Menu size={18} aria-hidden="true" />
        </button>

        <nav aria-label="Breadcrumb" className="min-w-0">
          <ol className="flex items-center gap-1.5 text-[13px]">
            {breadcrumbs.map((crumb, index) => (
              <li key={`${crumb.label}-${index}`} className="flex min-w-0 items-center gap-1.5">
                {index > 0 && (
                  <ChevronRight
                    size={14}
                    aria-hidden="true"
                    className="shrink-0 text-slate-500"
                  />
                )}
                {crumb.href ? (
                  <Link
                    href={crumb.href}
                    className="inline-flex min-h-11 items-center truncate font-medium text-slate-800 transition-colors duration-150 hover:text-black"
                  >
                    {crumb.label}
                  </Link>
                ) : (
                  <span aria-current="page" className="max-w-[160px] truncate font-semibold text-black sm:max-w-[280px]">
                    {crumb.label}
                  </span>
                )}
              </li>
            ))}
          </ol>
        </nav>
      </div>

      <div className="flex shrink-0 items-center gap-3">
        <div className="flex items-center gap-2.5 rounded-full border border-slate-200/90 bg-slate-50/80 py-1 pr-3 pl-1">
          <span
            aria-hidden="true"
            className="flex h-7 w-7 items-center justify-center rounded-full bg-teal-700 text-[11px] font-semibold text-white"
          >
            {getInitials(userName)}
          </span>
          <span className="hidden max-w-[150px] truncate text-xs font-semibold text-slate-800 sm:inline">
            {userName ?? "…"}
          </span>
        </div>

        <button
          type="button"
          onClick={onLogout}
          className="inline-flex min-h-11 items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 transition-all duration-150 hover:border-slate-300 hover:bg-slate-50 hover:text-black"
        >
          <LogOut size={13} aria-hidden="true" />
          <span className="hidden sm:inline">Sign out</span>
        </button>
      </div>
    </header>
  );
}
