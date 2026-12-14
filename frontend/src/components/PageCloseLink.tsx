import { X } from "lucide-react";
import { Link } from "react-router-dom";

export function PageCloseLink({ label }: { label: string }) {
  return (
    <Link
      to="/"
      aria-label={label}
      title={label}
      className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md px-2 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
    >
      <X className="h-4 w-4" />
      <span className="hidden sm:inline">Close</span>
    </Link>
  );
}
