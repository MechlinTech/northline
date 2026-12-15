"use client";

import { useEffect } from "react";
import { createPortal } from "react-dom";
import { Download, ExternalLink, FileText, X } from "lucide-react";

export function ResumeViewer({
  name,
  url,
  onClose,
}: {
  name: string;
  url: string;
  onClose: () => void;
}) {
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  if (typeof document === "undefined") return null;

  // Portal to body so transformed/animating page wrappers can't trap the fixed overlay.
  return createPortal(
    <div
      className="fixed inset-0 z-50 flex bg-slate-950/50 p-3 backdrop-blur-xs md:p-6"
      role="dialog"
      aria-modal="true"
      aria-label={`Preview: ${name}`}
      onClick={onClose}
    >
      <div
        className="mx-auto flex h-full w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-4 border-b border-slate-200 bg-slate-50/80 px-5 py-3.5">
          <div className="flex min-w-0 items-center gap-3">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-teal-50 text-teal-700">
              <FileText size={15} aria-hidden="true" />
            </span>
            <p className="truncate text-sm font-semibold text-black">{name}</p>
            <span className="hidden rounded-full border border-slate-200 bg-white px-2.5 py-0.5 font-mono text-[10px] font-medium text-slate-600 uppercase sm:inline">
              PDF Preview
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <a
              href={url}
              download={name}
              className="inline-flex min-h-11 items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 transition-colors duration-150 hover:bg-slate-50 hover:text-black"
            >
              <Download size={13} aria-hidden="true" />
              Download
            </a>
            <a
              href={url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex min-h-11 items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 transition-colors duration-150 hover:bg-slate-50 hover:text-black"
            >
              <ExternalLink size={13} aria-hidden="true" />
              New tab
            </a>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close preview"
              className="inline-flex h-11 w-11 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-600 transition-colors duration-150 hover:bg-slate-50 hover:text-black"
            >
              <X size={16} aria-hidden="true" />
            </button>
          </div>
        </div>
        <iframe src={url} title={name} className="min-h-0 flex-1 bg-slate-100" />
      </div>
    </div>,
    document.body,
  );
}
