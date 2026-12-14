import { Loader2, Upload } from "lucide-react";

export function OverviewHeader({
  name,
  showUpload,
  uploading,
  onUploadClick,
}: {
  name?: string;
  showUpload: boolean;
  uploading: boolean;
  onUploadClick: () => void;
}) {
  return (
    <header className="flex flex-col gap-5 md:flex-row md:items-center md:justify-between">
      <div>
        <h1 className="text-2xl leading-tight font-semibold tracking-tight text-black sm:text-3xl">
          Welcome back{name ? `, ${name}` : ""}
        </h1>
        <p className="mt-1 text-sm text-slate-600">Your search at a glance.</p>
      </div>

      {showUpload && (
        <div className="flex shrink-0 items-center gap-3">
          <button
            type="button"
            onClick={onUploadClick}
            disabled={uploading}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-teal-700 px-4 py-2.5 text-sm font-semibold text-white transition-all duration-150 hover:bg-teal-800 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-60"
          >
            {uploading ? (
              <Loader2 size={15} className="animate-spin" aria-hidden="true" />
            ) : (
              <Upload size={15} aria-hidden="true" />
            )}
            {uploading ? "Uploading…" : "Upload resume"}
          </button>
        </div>
      )}
    </header>
  );
}
