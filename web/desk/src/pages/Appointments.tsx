import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, ChevronLeft, ChevronRight, QrCode } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Empty, ErrorNote, Spinner, inputCls } from "../components/ui";
import { api } from "../lib/api";
import { label, time } from "../lib/format";

type Row = {
  id: string; service_id: string; service: string; student: string; starts_at: string; ends_at: string; status: string;
  venue: string | null; reason: string | null; checkin_code: string | null; staff_id: string | null;
};
type Service = { id: string; name: string };
type CheckinResult = { appointment_id: string; status: string; queue_no: number; position: number };

const sastToday = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Johannesburg" }).format(new Date());
const shift = (d: string, n: number) => {
  const x = new Date(`${d}T12:00:00Z`);
  x.setUTCDate(x.getUTCDate() + n);
  return x.toISOString().slice(0, 10);
};
const tone = (s: string) => (s === "checked_in" ? "violet" : s === "in_progress" ? "blue" : s === "completed" ? "green" : s === "no_show" ? "red" : s === "cancelled" ? "slate" : "amber");

/** Counter view (FR-CC-AP-04/05): one day's bookings, walk-up check-in by code, and the visit outcome. */
export function AppointmentsPage() {
  const qc = useQueryClient();
  const [day, setDay] = useState(sastToday);
  const [service, setService] = useState("");
  const [mine, setMine] = useState(false);
  const [code, setCode] = useState("");
  const [checked, setChecked] = useState<CheckinResult | null>(null);
  const services = useQuery({ queryKey: ["services"], queryFn: () => api<{ items: Service[] }>("/services") });
  const q = useQuery({
    queryKey: ["appointments", day, service, mine],
    queryFn: () => api<{ items: Row[] }>("/appointments", { query: { day, service_id: service, mine } }),
    refetchInterval: 30_000,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["appointments"] });
  const checkinCode = useMutation({
    mutationFn: () => api<CheckinResult>("/appointments/checkin", { method: "POST", body: { code: code.trim() } }),
    onSuccess: (r) => { setChecked(r); setCode(""); refresh(); },
  });
  const checkin = useMutation({ mutationFn: (id: string) => api<CheckinResult>(`/appointments/${id}/checkin`, { method: "POST" }), onSuccess: (r) => { setChecked(r); refresh(); } });
  const update = useMutation({
    mutationFn: ({ id, status }: { id: string; status: string }) => api(`/appointments/${id}`, { method: "PATCH", body: { status } }),
    onSuccess: refresh,
  });
  const rows = q.data?.items ?? [];
  const counts = rows.reduce<Record<string, number>>((m, r) => ({ ...m, [r.status]: (m[r.status] ?? 0) + 1 }), {});

  return (
    <div className="scroll-thin h-full overflow-y-auto p-6">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h1 className="mr-2 text-xl font-semibold">Appointments</h1>
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="sm" onClick={() => setDay((d) => shift(d, -1))} aria-label="Previous day"><ChevronLeft className="size-4" aria-hidden /></Button>
          <input type="date" className={`${inputCls} !w-40`} value={day} onChange={(e) => setDay(e.target.value || sastToday())} aria-label="Day" />
          <Button variant="ghost" size="sm" onClick={() => setDay((d) => shift(d, 1))} aria-label="Next day"><ChevronRight className="size-4" aria-hidden /></Button>
          <Button variant="secondary" size="sm" onClick={() => setDay(sastToday())}>Today</Button>
        </div>
        <select className={`${inputCls} !w-64`} value={service} onChange={(e) => setService(e.target.value)} aria-label="Service">
          <option value="">All services</option>
          {services.data?.items.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <label className="flex items-center gap-1.5 text-sm"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> Only mine</label>
      </div>

      <div className="mb-4 grid items-start gap-4 lg:grid-cols-[1fr_24rem]">
        <div className="flex flex-wrap gap-2 text-sm">
          {["booked", "checked_in", "in_progress", "completed", "no_show", "cancelled"].map((s) => (
            <span key={s} className="flex min-w-24 flex-col rounded-lg bg-white px-3 py-2 shadow-card ring-1 ring-slate-200"><b className="font-display text-xl tabular-nums">{counts[s] ?? 0}</b><span className="text-xs text-slate-600">{label(s)}</span></span>
          ))}
        </div>
        <form className="rounded-lg bg-white p-3 ring-1 ring-slate-200" onSubmit={(e) => { e.preventDefault(); if (code.trim()) checkinCode.mutate(); }}>
          <label className="mb-1 flex items-center gap-1.5 text-sm font-medium" htmlFor="walkup"><QrCode className="size-4" aria-hidden /> Check in by code or QR scan</label>
          <div className="flex gap-2">
            <input id="walkup" className={`${inputCls} font-mono uppercase placeholder:font-sans placeholder:normal-case`} placeholder="For example K7M2QX" maxLength={12} value={code} onChange={(e) => setCode(e.target.value)} />
            <Button type="submit" className="shrink-0 whitespace-nowrap" disabled={!code.trim() || checkinCode.isPending}>Check in</Button>
          </div>
          {checkinCode.error && <p className="mt-1 text-sm text-red-700">{(checkinCode.error as Error).message}</p>}
        </form>
      </div>
      {checked && (
        <p className="mb-4 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-900" role="status">
          Checked in. Queue number <b>{checked.queue_no}</b>, position {checked.position} for this service.
          <button className="ml-3 underline" onClick={() => setChecked(null)}>Dismiss</button>
        </p>
      )}
      {(checkin.error || update.error) && <ErrorNote error={checkin.error ?? update.error} />}

      {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : rows.length === 0 ? (
        <Empty title="No appointments on this day"><CalendarDays className="mx-auto mt-2 size-6 text-slate-400" aria-hidden /></Empty>
      ) : (
        <table className="w-full overflow-hidden rounded-lg bg-white text-sm ring-1 ring-slate-200">
          <thead className="bg-slate-50 text-left text-xs text-slate-600">
            <tr><th className="px-3 py-2">Time</th><th className="px-3 py-2">Student</th><th className="px-3 py-2">Service</th><th className="px-3 py-2">About</th><th className="px-3 py-2">Status</th><th className="px-3 py-2 text-right">Actions</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((r) => (
              <tr key={r.id} className={r.status === "cancelled" ? "text-slate-400" : ""}>
                <td className="px-3 py-2 tabular-nums">{time(r.starts_at)}–{time(r.ends_at)}</td>
                <td className="px-3 py-2">{r.student}</td>
                <td className="px-3 py-2">{r.service}<div className="text-xs text-slate-500">{r.venue}</div></td>
                <td className="max-w-56 truncate px-3 py-2 text-slate-600" title={r.reason ?? ""}>{r.reason ?? "-"}</td>
                <td className="px-3 py-2"><Badge tone={tone(r.status)}>{label(r.status)}</Badge></td>
                <td className="px-3 py-2">
                  <div className="flex justify-end gap-1">
                    {r.status === "booked" && <Button size="sm" variant="secondary" disabled={checkin.isPending} onClick={() => checkin.mutate(r.id)}>Check in</Button>}
                    {r.status === "checked_in" && <Button size="sm" onClick={() => update.mutate({ id: r.id, status: "in_progress" })}>Start</Button>}
                    {r.status === "in_progress" && <Button size="sm" onClick={() => update.mutate({ id: r.id, status: "completed" })}>Complete</Button>}
                    {["booked", "checked_in"].includes(r.status) && (
                      <Button size="sm" variant="ghost" onClick={() => { if (window.confirm(`Mark ${r.student} as a no-show?`)) update.mutate({ id: r.id, status: "no_show" }); }}>No-show</Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
