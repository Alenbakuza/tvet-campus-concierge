/** South African formats (section 9.4): R 1 234,56; dates yyyy/MM/dd; 24-hour times in SAST. */

const TZ = "Africa/Johannesburg";

function parts(iso: string | Date, opts: Intl.DateTimeFormatOptions) {
  const d = typeof iso === "string" ? new Date(iso) : iso;
  return Object.fromEntries(new Intl.DateTimeFormat("en-ZA", { timeZone: TZ, ...opts }).formatToParts(d).map((p) => [p.type, p.value]));
}

export function date(iso: string | Date | null | undefined): string {
  if (!iso) return "-";
  if (typeof iso === "string" && /^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso.replace(/-/g, "/");
  const p = parts(iso, { year: "numeric", month: "2-digit", day: "2-digit" });
  return `${p.year}/${p.month}/${p.day}`;
}

export function time(iso: string | Date | null | undefined): string {
  if (!iso) return "-";
  const p = parts(iso, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return `${p.hour}:${p.minute}`;
}

export function dateTime(iso: string | Date | null | undefined): string {
  return iso ? `${date(iso)} ${time(iso)}` : "-";
}

export function weekday(iso: string | Date, lang: "en" | "zu" = "en"): string {
  return new Intl.DateTimeFormat(lang === "zu" ? "zu-ZA" : "en-ZA", { timeZone: TZ, weekday: "long", day: "numeric", month: "long" }).format(
    typeof iso === "string" ? new Date(iso) : iso,
  );
}

export function dayKey(iso: string): string {
  return date(iso);
}

export function money(v: string | number | null | undefined): string {
  const n = Number(v ?? 0);
  const [w, f] = Math.abs(n).toFixed(2).split(".");
  return `${n < 0 ? "-" : ""}R ${w.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${f}`;
}

export function relative(iso: string): string {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  if (h < 24) return `${h} h ago`;
  return date(iso);
}

export const label = (s: string | null | undefined) => (s ?? "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
