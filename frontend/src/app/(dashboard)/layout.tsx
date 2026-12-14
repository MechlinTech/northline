import { Suspense } from "react";
import DashboardLayoutClient from "./dashboard-layout-client";
import { BrandMark } from "../../components/ui/brand-mark";

export const instant = false;

export default function DashboardLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <Suspense
      fallback={
        <div className="auth-ambient flex flex-1 items-center justify-center p-8">
          <div className="flex flex-col items-center gap-3.5 text-center">
            <BrandMark className="h-9 w-9" />
            <p className="text-xs font-medium text-slate-700">Loading workspace…</p>
          </div>
        </div>
      }
    >
      <DashboardLayoutClient>{children}</DashboardLayoutClient>
    </Suspense>
  );
}
