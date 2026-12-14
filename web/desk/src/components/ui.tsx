import { clsx } from "clsx";
import { AlertTriangle, CircleCheck, Clock, Globe, Loader2, MessageCircle, Pause, Phone, Smartphone } from "lucide-react";
import type { ReactNode } from "react";
import type { Sla } from "../lib/types";
import { label, minutesLabel } from "../lib/format";

export function Button({ children, variant = "primary", size = "md", className, ...rest }:
  React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md" }) {
  return (
    <button
      {...rest}
      className={clsx(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition duration-150 ease-out active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100",
        size === "sm" ? "px-2.5 py-1 text-xs" : "px-3.5 py-2 text-sm",
        variant === "primary" && "bg-brand-600 text-white hover:bg-brand-700",
        variant === "secondary" && "border border-slate-300 bg-white text-slate-800 hover:bg-slate-50",
        variant === "ghost" && "text-slate-700 hover:bg-slate-100",
        variant === "danger" && "bg-red-600 text-white hover:bg-red-700",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function Badge({ children, tone = "slate", className }: { children: ReactNode; tone?: "slate" | "blue" | "amber" | "red" | "green" | "violet"; className?: string }) {
  const tones = {
    slate: "bg-slate-100 text-slate-700 ring-slate-200",
    blue: "bg-blue-50 text-blue-800 ring-blue-200",
    amber: "bg-amber-50 text-amber-900 ring-amber-200",
    red: "bg-red-50 text-red-800 ring-red-200",
    green: "bg-emerald-50 text-emerald-800 ring-emerald-200",
    violet: "bg-violet-50 text-violet-800 ring-violet-200",
  };
  return <span className={clsx("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium ring-1 ring-inset", tones[tone], className)}>{children}</span>;
}

export function PriorityBadge({ priority }: { priority: string }) {
  const tone = priority === "urgent" ? "red" : priority === "high" ? "amber" : priority === "low" ? "slate" : "blue";
  return <Badge tone={tone}>{priority === "urgent" && <AlertTriangle className="size-3" aria-hidden />}{label(priority)}</Badge>;
}

export function StatusBadge({ status }: { status: string }) {
  const tone = status === "new" ? "violet" : status === "open" ? "blue" : status.startsWith("pending") || status === "on_hold" ? "amber" : status === "resolved" ? "green" : "slate";
  return <Badge tone={tone}>{label(status)}</Badge>;
}

export function ChannelIcon({ channel, className }: { channel: string | null | undefined; className?: string }) {
  const c = clsx("size-4", className);
  if (channel === "whatsapp") return <MessageCircle className={clsx(c, "text-emerald-600")} aria-label="WhatsApp" />;
  if (channel === "sms") return <Phone className={clsx(c, "text-sky-600")} aria-label="SMS" />;
  if (channel === "pwa" || channel === "app") return <Smartphone className={clsx(c, "text-violet-600")} aria-label="Student app" />;
  return <Globe className={clsx(c, "text-slate-500")} aria-label={channel ?? "Other"} />;
}

/** SLA countdown: colour plus icon plus text (A-04 accessibility rule). */
export function SlaChip({ sla, compact }: { sla: Sla; compact?: boolean }) {
  const s = sla.first_response && !sla.first_response.done_at ? { ...sla.first_response, kind: "First reply" } : sla.resolution ? { ...sla.resolution, kind: "Resolve" } : null;
  if (!s) return null;
  if (s.done_at) return <Badge tone="green"><CircleCheck className="size-3" aria-hidden />{s.met ? "Met" : "Missed"}</Badge>;
  if (sla.paused || s.paused) return <Badge tone="slate"><Pause className="size-3" aria-hidden />Paused</Badge>;
  const m = s.minutes_left ?? 0;
  const tone = m < 0 ? "red" : m < 60 ? "amber" : "slate";
  return (
    <Badge tone={tone}>
      {m < 0 ? <AlertTriangle className="size-3" aria-hidden /> : <Clock className="size-3" aria-hidden />}
      {!compact && <span className="font-normal">{s.kind}:</span>}
      {minutesLabel(m)}
    </Badge>
  );
}

export function Spinner({ label: text = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-sm text-slate-500" role="status">
      <Loader2 className="size-4 animate-spin" aria-hidden /> {text}
    </div>
  );
}

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = error instanceof Error ? error.message : "Something went wrong";
  return (
    <div className="m-4 flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800" role="alert">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="flex-1">{msg}</div>
      {onRetry && <Button size="sm" variant="secondary" onClick={onRetry}>Try again</Button>}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-1 p-10 text-center text-slate-500">
      <p className="font-medium text-slate-700">{title}</p>
      {children}
    </div>
  );
}

export function Field({ label: text, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{text}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export const inputCls = "w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm shadow-sm focus:border-brand-500 focus:outline-none";
