import { clsx } from "clsx";
import { AlertTriangle, ChevronLeft, Clock, Loader2, RefreshCw } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import { dateTime } from "../lib/format";
import { useT } from "../lib/i18n";

export const inputCls =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-base shadow-sm focus:border-brand-600 focus:outline-none";

export function Button({ variant = "primary", className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger" }) {
  return (
    <button
      {...rest}
      className={clsx(
        "inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 py-2 text-[15px] font-semibold transition duration-150 ease-out active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100",
        variant === "primary" && "bg-brand-600 text-white shadow-sm shadow-brand-900/20 hover:bg-brand-700",
        variant === "secondary" && "border border-slate-300 bg-white text-slate-800 hover:bg-slate-50",
        variant === "ghost" && "text-brand-700 hover:bg-brand-50",
        variant === "danger" && "border border-red-300 bg-white text-red-700 hover:bg-red-50",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function Card({ title, icon: Icon, to, children, className, action }: { title?: string; icon?: typeof Clock; to?: string; children: ReactNode; className?: string; action?: ReactNode }) {
  const body = (
    <section className={clsx("rounded-2xl bg-white p-4 shadow-card ring-1 ring-slate-200/80", to && "transition transition duration-200 hover:-translate-y-0.5 hover:shadow-lift hover:ring-brand-500", className)}>
      {title && (
        <div className="mb-2 flex items-center gap-2">
          {Icon && <Icon className="size-4 text-brand-600" aria-hidden />}
          <h2 className="text-sm font-semibold text-slate-700">{title}</h2>
          {action && <div className="ml-auto">{action}</div>}
        </div>
      )}
      {children}
    </section>
  );
  return to ? <Link to={to} className="block rounded-2xl">{body}</Link> : body;
}

export function Page({ title, back, children, action, wide }: { title: string; back?: boolean; children: ReactNode; action?: ReactNode; wide?: boolean }) {
  const nav = useNavigate();
  return (
    <div className={clsx("mx-auto w-full max-w-2xl px-4 pt-4 pb-24 lg:px-8 lg:pt-8 lg:pb-12", wide ? "lg:max-w-6xl" : "lg:max-w-4xl")}>
      <div className="mb-4 flex items-center gap-2">
        {back && (
          <button className="-ml-2 rounded-full p-2 hover:bg-slate-200" onClick={() => nav(-1)} aria-label="Back">
            <ChevronLeft className="size-5" aria-hidden />
          </button>
        )}
        <h1 className="text-xl font-bold lg:text-2xl">{title}</h1>
        {action && <div className="ml-auto">{action}</div>}
      </div>
      <div className="space-y-4">{children}</div>
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 p-6 text-sm text-slate-500" role="status">
      <Loader2 className="size-4 animate-spin" aria-hidden /> {label}
    </div>
  );
}

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const t = useT();
  return (
    <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800" role="alert">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="flex-1">{(error as Error)?.message ?? String(error)}</div>
      {onRetry && <button className="font-semibold underline" onClick={onRetry}>{t("tryAgain")}</button>}
    </div>
  );
}

export function Empty({ children }: { children?: ReactNode }) {
  const t = useT();
  return <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">{children ?? t("nothingHere")}</p>;
}

/** Every status value shows its source and time (FR-CC-SD-02). */
export function AsAt({ at, source, stale, onRefresh }: { at: string | null | undefined; source?: string; stale?: boolean; onRefresh?: () => void }) {
  const t = useT();
  return (
    <div className={clsx("mt-2 flex items-center gap-1.5 text-xs", stale ? "text-amber-700" : "text-slate-500")}>
      <Clock className="size-3" aria-hidden />
      {source && <span>{t("source", { s: source })} ·</span>}
      <span>{at ? t("asAt", { t: dateTime(at) }) : "-"}</span>
      {stale && <span>· {t("stale")}</span>}
      {onRefresh && (
        <button className="ml-auto inline-flex items-center gap-1 rounded px-1.5 py-1 font-medium text-brand-700 hover:bg-brand-50" onClick={onRefresh}>
          <RefreshCw className="size-3" aria-hidden /> {t("refresh")}
        </button>
      )}
    </div>
  );
}

export function Pill({ tone = "slate", children }: { tone?: "slate" | "green" | "amber" | "red" | "blue"; children: ReactNode }) {
  return (
    <span className={clsx("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
      tone === "slate" && "bg-slate-100 text-slate-700", tone === "green" && "bg-emerald-100 text-emerald-800",
      tone === "amber" && "bg-amber-100 text-amber-900", tone === "red" && "bg-red-100 text-red-800", tone === "blue" && "bg-brand-100 text-brand-700")}>
      {children}
    </span>
  );
}

export function Field({ label, children, hint, error }: { label: string; children: ReactNode; hint?: string; error?: string }) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-medium text-slate-700">{label}</span>
      {children}
      {hint && !error && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
      {error && <span className="mt-1 block text-xs text-red-700">{error}</span>}
    </label>
  );
}

export function Unavailable({ onRetry }: { onRetry?: () => void }) {
  const t = useT();
  return (
    <div className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
      {t("unavailable")}{" "}
      <Link to="/requests/new" className="font-semibold underline">{t("newRequest")}</Link>
      {onRetry && <button className="ml-2 font-semibold underline" onClick={onRetry}>{t("tryAgain")}</button>}
    </div>
  );
}
