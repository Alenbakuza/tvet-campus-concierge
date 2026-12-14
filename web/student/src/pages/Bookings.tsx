import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { CalendarPlus, MapPin } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { Button, Card, Empty, ErrorNote, Field, inputCls, Page, Pill, Spinner } from "../components/ui";
import { api, ApiError, newKey, token } from "../lib/api";
import { dateTime, dayKey, label, time, weekday } from "../lib/format";
import { useLang, useT } from "../lib/i18n";
import type { Appointment, Service, Slot } from "../lib/types";

const tone = (s: string) => (s === "booked" || s === "checked_in" ? "blue" : s === "completed" ? "green" : s === "no_show" ? "red" : "slate");

/** S-10: my bookings, upcoming and past. */
export function BookingsPage() {
  const t = useT();
  const [scope, setScope] = useState<"upcoming" | "past">("upcoming");
  const q = useQuery({ queryKey: ["appointments", scope], queryFn: () => api<{ items: Appointment[] }>("/me/appointments", { query: { scope } }) });
  return (
    <Page title={t("myBookings")} action={<Link to="/bookings/new" className="inline-flex min-h-11 items-center gap-1 rounded-xl bg-brand-600 px-3 text-sm font-semibold text-white"><CalendarPlus className="size-4" aria-hidden />{t("book")}</Link>}>
      <div className="flex gap-1 rounded-xl bg-slate-200 p-1" role="tablist">
        {(["upcoming", "past"] as const).map((s) => (
          <button key={s} role="tab" aria-selected={scope === s} onClick={() => setScope(s)}
            className={clsx("min-h-10 flex-1 rounded-lg text-sm font-medium", scope === s ? "bg-white shadow-sm" : "text-slate-600")}>{label(s)}</button>
        ))}
      </div>
      {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : q.data!.items.length === 0 ? <Empty /> : (
        <ul className="grid gap-3 lg:grid-cols-2">
          {q.data!.items.map((a) => (
            <li key={a.id}>
              <Link to={`/bookings/${a.id}`} className="block rounded-2xl bg-white p-4 shadow-card ring-1 ring-slate-200/80 transition duration-200 hover:-translate-y-0.5 hover:shadow-lift hover:ring-brand-500">
                <div className="flex items-center gap-2"><span className="flex-1 font-semibold">{a.service}</span><Pill tone={tone(a.status)}>{label(a.status)}</Pill></div>
                <div className="text-sm text-slate-600">{dateTime(a.starts_at)} · {a.venue}</div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}

function SlotPicker({ serviceId, onPick, picked }: { serviceId: string; onPick: (s: Slot) => void; picked: Slot | null }) {
  const { lang } = useLang();
  const q = useQuery({ queryKey: ["slots", serviceId], queryFn: () => api<{ items: Slot[] }>(`/services/${serviceId}/slots`), staleTime: 15_000 });
  const days = useMemo(() => {
    const m = new Map<string, Slot[]>();
    for (const s of q.data?.items ?? []) m.set(dayKey(s.starts_at), [...(m.get(dayKey(s.starts_at)) ?? []), s]);
    return [...m.entries()];
  }, [q.data]);
  const [day, setDay] = useState<string | null>(null);
  useEffect(() => { if (!day && days.length) setDay(days[0][0]); }, [days, day]);
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorNote error={q.error} onRetry={() => q.refetch()} />;
  if (!days.length) return <Empty>No open times in the next two weeks. Try again later or ask in chat.</Empty>;
  const slots = days.find(([k]) => k === day)?.[1] ?? [];
  return (
    <div className="space-y-3">
      <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1">
        {days.map(([k, l]) => (
          <button key={k} onClick={() => setDay(k)} className={clsx("min-h-14 shrink-0 rounded-xl px-3 text-sm ring-1", day === k ? "bg-brand-600 text-white ring-brand-600" : "bg-white ring-slate-200")}>
            <div className="font-semibold">{weekday(l[0].starts_at, lang).split(" ")[0]}</div>
            <div className="text-xs">{l[0].starts_at.slice(5, 10).replace("-", "/")}</div>
          </button>
        ))}
      </div>
      <div className="grid grid-cols-3 gap-2 sm:grid-cols-4 lg:grid-cols-6">
        {slots.map((s) => (
          <button key={s.slot} onClick={() => onPick(s)} aria-pressed={picked?.slot === s.slot}
            className={clsx("min-h-11 rounded-xl text-sm font-medium tabular-nums ring-1", picked?.slot === s.slot ? "bg-brand-600 text-white ring-brand-600" : "bg-white ring-slate-200 transition duration-200 hover:-translate-y-0.5 hover:shadow-lift hover:ring-brand-500")}>
            {time(s.starts_at)}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Book: choose a service, then a time, then confirm. Also used to reschedule (?reschedule=<id>). */
export function BookPage() {
  const t = useT();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const rescheduleId = params.get("reschedule");
  const presetService = params.get("service");
  const services = useQuery({ queryKey: ["services"], queryFn: () => api<{ items: Service[] }>("/services") });
  const [service, setService] = useState<Service | null>(null);
  const [slot, setSlot] = useState<Slot | null>(null);
  const [reason, setReason] = useState("");
  const [key] = useState(newKey);
  useEffect(() => {
    if (presetService && services.data && !service) setService(services.data.items.find((s) => s.id === presetService) ?? null);
  }, [presetService, services.data, service]);
  const m = useMutation({
    mutationFn: () =>
      rescheduleId
        ? api<Appointment>(`/me/appointments/${rescheduleId}`, { method: "PATCH", body: { action: "reschedule", slot: slot!.slot } })
        : api<Appointment>("/me/appointments", { method: "POST", body: { slot: slot!.slot, reason: reason.trim() || null }, headers: { "Idempotency-Key": key } }),
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ["appointments"] });
      nav(`/bookings/${a.id}`, { replace: true });
    },
    onError: (e) => {
      if (e instanceof ApiError && e.code === "SLOT_UNAVAILABLE") {
        setSlot(null);
        qc.invalidateQueries({ queryKey: ["slots"] });
      }
    },
  });

  return (
    <Page title={rescheduleId ? t("reschedule") : t("book")} back>
      {!service ? (
        <>
          <h2 className="font-semibold">{t("chooseService")}</h2>
          {services.isPending ? <Spinner /> : services.error ? <ErrorNote error={services.error} /> : (
            <ul className="grid gap-3 lg:grid-cols-2">
              {services.data!.items.map((s) => (
                <li key={s.id}>
                  <button className="w-full rounded-2xl bg-white p-4 text-left shadow-card ring-1 ring-slate-200/80 transition duration-200 hover:-translate-y-0.5 hover:shadow-lift hover:ring-brand-500" onClick={() => setService(s)}>
                    <div className="font-semibold">{s.name}</div>
                    {s.description && <p className="text-sm text-slate-600">{s.description}</p>}
                    <p className="mt-1 text-xs text-slate-500">{s.duration_min} minutes · {s.venue}</p>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <>
          <Card>
            <div className="flex items-center gap-2"><b className="flex-1">{service.name}</b>{!rescheduleId && !presetService && <button className="text-sm text-brand-700 underline" onClick={() => { setService(null); setSlot(null); }}>Change</button>}</div>
            <p className="text-sm text-slate-600"><MapPin className="mr-1 inline size-3.5" aria-hidden />{service.venue} · {service.duration_min} minutes</p>
          </Card>
          <h2 className="font-semibold">{t("chooseTime")}</h2>
          <SlotPicker serviceId={service.id} picked={slot} onPick={setSlot} />
          {slot && (
            <Card>
              <p className="text-sm"><b>{dateTime(slot.starts_at)}</b> at {slot.venue}</p>
              {service.what_to_bring && <p className="mt-1 text-sm text-slate-600">Bring: {service.what_to_bring}</p>}
              <p className="mt-1 text-xs text-slate-500">You can cancel or change up to {service.cancel_cutoff_hours} hours before.</p>
              {!rescheduleId && (
                <Field label="What is it about? (optional)">
                  <input className={inputCls} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
                </Field>
              )}
              {m.error ? <div className="mt-2"><ErrorNote error={m.error} /></div> : null}
              <Button className="mt-3 w-full" onClick={() => m.mutate()} disabled={m.isPending}>{t("confirm")}</Button>
            </Card>
          )}
        </>
      )}
    </Page>
  );
}

/** Booking detail with QR check-in pass. The QR image is cached for offline use by the service worker. */
export function BookingDetailPage() {
  const t = useT();
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["appointments", "all"], queryFn: () => api<{ items: Appointment[] }>("/me/appointments", { query: { scope: "all" } }) });
  const a = q.data?.items.find((x) => x.id === id);
  const [qr, setQr] = useState<string | null>(null);
  useEffect(() => {
    if (!a?.checkin_code) return;
    let url: string | null = null;
    void (async () => {
      const tk = await token();
      const r = await fetch(`/api/v1/concierge/me/appointments/${a.id}/qr.svg`, { headers: tk ? { Authorization: `Bearer ${tk}` } : {} }).catch(() => null);
      if (r?.ok) { url = URL.createObjectURL(await r.blob()); setQr(url); }
    })();
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [a?.id, a?.checkin_code]);
  const cancel = useMutation({
    mutationFn: () => api(`/me/appointments/${id}`, { method: "PATCH", body: { action: "cancel" } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["appointments"] }); nav("/bookings", { replace: true }); },
  });
  if (q.isPending) return <Spinner />;
  if (q.error) return <Page title={t("bookings")} back><ErrorNote error={q.error} /></Page>;
  if (!a) return <Page title={t("bookings")} back><Empty /></Page>;
  return (
    <Page title={a.service ?? t("bookings")} back>
      <Card>
        <Pill tone={tone(a.status)}>{label(a.status)}</Pill>
        <p className="mt-2 text-lg font-semibold">{dateTime(a.starts_at)} to {time(a.ends_at)}</p>
        <p className="text-sm text-slate-600"><MapPin className="mr-1 inline size-3.5" aria-hidden />{a.venue}</p>
        {a.what_to_bring && <p className="mt-2 text-sm">Bring: {a.what_to_bring}</p>}
        {a.reason && <p className="mt-1 text-sm text-slate-600">About: {a.reason}</p>}
      </Card>
      {a.checkin_code && (
        <Card title={t("checkInCode")}>
          <div className="flex flex-col items-center gap-2">
            {qr ? <img src={qr} alt={`QR code for check-in code ${a.checkin_code}`} className="size-48" /> : <div className="size-48 animate-pulse rounded bg-slate-100" />}
            <div className="font-mono text-3xl font-bold tracking-widest">{a.checkin_code}</div>
            <p className="text-center text-xs text-slate-500">Show this at the counter or type the code at the kiosk. Check-in opens 30 minutes before your time.</p>
          </div>
        </Card>
      )}
      {a.status === "booked" && (a.can_change ? (
        <div className="flex gap-2">
          <Button variant="secondary" className="flex-1" onClick={() => nav(`/bookings/new?service=${a.service_id}&reschedule=${a.id}`)}>{t("reschedule")}</Button>
          <Button variant="danger" className="flex-1" disabled={cancel.isPending} onClick={() => { if (window.confirm("Cancel this booking?")) cancel.mutate(); }}>{t("cancel")}</Button>
        </div>
      ) : <p className="text-sm text-slate-600">It is too close to the time to change this booking online. Please contact the office.</p>)}
      {cancel.error ? <ErrorNote error={cancel.error} /> : null}
    </Page>
  );
}
