const SAST = "Africa/Johannesburg";

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  const p = new Intl.DateTimeFormat("en-ZA", { timeZone: SAST, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(d);
  const g = (t: string) => p.find((x) => x.type === t)?.value ?? "";
  return `${g("year")}/${g("month")}/${g("day")} ${g("hour")}:${g("minute")}`;
}

export function time(iso: string | null | undefined): string {
  if (!iso) return "-";
  return new Intl.DateTimeFormat("en-ZA", { timeZone: SAST, hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(iso));
}

export function relative(iso: string): string {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  if (h < 24) return `${h} h ago`;
  return `${Math.round(h / 24)} d ago`;
}

export function duration(m: number): string {
  const a = Math.abs(Math.round(m));
  return a < 60 ? `${a} min` : a < 1440 ? `${Math.floor(a / 60)} h ${a % 60} min` : `${Math.floor(a / 1440)} d ${Math.floor((a % 1440) / 60)} h`;
}

/** Time left on an SLA clock (negative means overdue). */
export function minutesLabel(m: number): string {
  return m < 0 ? `${duration(m)} over` : `${duration(m)} left`;
}

const CHANNELS: Record<string, string> = { whatsapp: "WhatsApp", sms: "SMS", pwa: "the student app", email: "email" };
export const channelName = (c: string) => CHANNELS[c] ?? c;

export function money(v: string | number): string {
  const n = Number(v);
  const [w, f] = Math.abs(n).toFixed(2).split(".");
  return `${n < 0 ? "-" : ""}R ${w.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${f}`;
}

export const label = (s: string) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
