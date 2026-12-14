import { useQuery } from "@tanstack/react-query";
import { Bell, BookOpen, CalendarClock, CalendarDays, ChevronRight, ClipboardList, FileText, GraduationCap, HandCoins, MessageCircle, Star, Wallet } from "lucide-react";
import { Link } from "react-router";
import { AsAt, Card, ErrorNote, Pill, Spinner, Unavailable } from "../components/ui";
import { api } from "../lib/api";
import { date, dateTime, label, money, relative, time, weekday } from "../lib/format";
import { useLang, useT } from "../lib/i18n";
import type { Notice } from "../components/Shell";
import type { Appointment, Summary, Survey, Ticket } from "../lib/types";

/** S-03: status cards and next actions. Each card shows its source and "as at" time. */
export function Home() {
  const t = useT();
  const { lang } = useLang();
  const q = useQuery({ queryKey: ["summary"], queryFn: () => api<Summary>("/me/status/summary"), staleTime: 60_000 });
  const appts = useQuery({ queryKey: ["appointments", "upcoming"], queryFn: () => api<{ items: Appointment[] }>("/me/appointments") });
  const tickets = useQuery({ queryKey: ["tickets"], queryFn: () => api<{ items: Ticket[] }>("/me/tickets", { query: { status: "open" } }) });
  const surveys = useQuery({ queryKey: ["surveys"], queryFn: () => api<{ items: Survey[] }>("/me/surveys/pending") });
  const notices = useQuery({ queryKey: ["notices"], queryFn: () => api<{ items: Notice[] }>("/me/notices"), staleTime: 60_000 });

  if (q.isPending) return <Spinner />;
  if (q.error) return <div className="p-4"><ErrorNote error={q.error} onRetry={() => q.refetch()} /></div>;
  const s = q.data!;
  const now = Date.now();
  const nextClass = s.timetable.data?.sessions.find((x) => new Date(x.ends_at).getTime() > now);
  const nextAppt = appts.data?.items[0];

  return (
    <div className="mx-auto max-w-2xl space-y-4 px-4 pt-4 pb-24 lg:max-w-6xl lg:space-y-6 lg:px-8 lg:pt-8 lg:pb-12">
      <h1 className="text-xl font-bold lg:text-2xl">{t("hello")}</h1>

      {surveys.data && surveys.data.items.length > 0 && (
        <Link to="/surveys" className="flex items-center gap-3 rounded-2xl bg-brand-600 p-4 text-white">
          <Star className="size-5" aria-hidden />
          <span className="flex-1 text-sm font-medium">{surveys.data.items[0].title}</span>
          <span className="text-sm underline">{t("surveys")}</span>
        </Link>
      )}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card title={t("timetable")} icon={CalendarClock} to="/status/timetable">
          {s.timetable.outcome === "unavailable" ? <Unavailable /> : nextClass ? (
            <div>
              <div className="text-lg font-semibold">{nextClass.subject}</div>
              <div className="text-sm text-slate-600">{weekday(nextClass.starts_at, lang)} · {time(nextClass.starts_at)} to {time(nextClass.ends_at)}</div>
              <div className="text-sm text-slate-600">{nextClass.venue}{nextClass.changed && <Pill tone="amber">Changed</Pill>}</div>
            </div>
          ) : <p className="text-sm text-slate-500">No upcoming classes.</p>}
          <AsAt at={s.timetable.as_at} stale={s.timetable.stale} />
        </Card>

        <Card title={t("fees")} icon={Wallet} to="/status/fees">
          {s.fees.outcome === "unavailable" || !s.fees.data ? <Unavailable /> : (
            <div>
              <div className="text-2xl font-bold tabular-nums">{money(s.fees.data.balance)}</div>
              <div className="text-sm text-slate-600">{money(s.fees.data.due_amount)} due {date(s.fees.data.due_date)}</div>
            </div>
          )}
          <AsAt at={s.fees.as_at} stale={s.fees.stale} />
        </Card>

        <Card title={t("funding")} icon={HandCoins} to="/status/funding">
          {s.funding.outcome === "unavailable" || !s.funding.data ? <Unavailable /> : (
            <div>
              <div className="font-semibold">{s.funding.data.funder === "none" ? "No funder on record" : s.funding.data.funder}</div>
              <Pill tone={s.funding.data.status === "approved" ? "green" : s.funding.data.status.includes("pending") ? "amber" : "slate"}>{label(s.funding.data.status)}</Pill>
              {s.funding.data.outstanding_documents.length > 0 && (
                <p className="mt-1 text-sm text-amber-800">Still needed: {s.funding.data.outstanding_documents.join(", ")}</p>
              )}
            </div>
          )}
          <AsAt at={s.funding.as_at} stale={s.funding.stale} />
        </Card>

        <Card title={t("registration")} icon={GraduationCap} to="/status/registration">
          {s.registration.outcome === "unavailable" || !s.registration.data ? <Unavailable /> : (
            <div>
              <Pill tone={s.registration.data.status === "registered" ? "green" : "amber"}>{label(s.registration.data.status)}</Pill>
              <p className="mt-1 text-sm text-slate-600">{s.registration.data.programme}</p>
              {s.registration.data.key_dates[0] && <p className="text-sm text-slate-600">{s.registration.data.key_dates[0][0]}: {date(s.registration.data.key_dates[0][1])}</p>}
            </div>
          )}
          <AsAt at={s.registration.as_at} stale={s.registration.stale} />
        </Card>
      </div>

      <Card title={t("bookings")} icon={CalendarDays} to="/bookings">
        {nextAppt ? (
          <p className="text-sm"><b>{nextAppt.service}</b> · {dateTime(nextAppt.starts_at)} · {nextAppt.venue}</p>
        ) : <p className="text-sm text-slate-500">{t("book")}</p>}
      </Card>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { to: "/chat", icon: MessageCircle, text: t("chat") },
          { to: "/requests", icon: ClipboardList, text: `${t("requests")}${tickets.data?.items.length ? ` (${tickets.data.items.length})` : ""}` },
          { to: "/documents", icon: FileText, text: t("documents") },
          { to: "/status/results", icon: BookOpen, text: t("results") },
        ].map((x) => (
          <Link key={x.to} to={x.to} className="flex min-h-20 flex-col items-center justify-center gap-1 rounded-2xl bg-white p-3 text-center text-sm font-medium shadow-card ring-1 ring-slate-200/80 transition duration-200 hover:-translate-y-0.5 hover:shadow-lift hover:ring-brand-500">
            <x.icon className="size-5 text-brand-600" aria-hidden />{x.text}
          </Link>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={t("notices")} icon={Bell} action={<Link to="/notices" className="text-sm font-medium text-brand-700 hover:underline">See all</Link>}>
          {notices.data?.items.length ? (
            <ul className="divide-y divide-slate-100">
              {notices.data.items.slice(0, 3).map((n) => (
                <li key={n.id} className="flex items-start gap-2 py-2">
                  {!n.read && <span className="mt-2 size-2 shrink-0 rounded-full bg-brand-600" aria-label="Unread" />}
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium">{n.title}</div>
                    <p className="line-clamp-2 text-sm text-slate-600">{n.body}</p>
                  </div>
                  <span className="shrink-0 text-xs text-slate-500">{relative(n.published_at)}</span>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-slate-500">{t("nothingHere")}</p>}
        </Card>
        <Card title={t("myRequests")} icon={ClipboardList} action={<Link to="/requests/new" className="text-sm font-medium text-brand-700 hover:underline">{t("newRequest")}</Link>}>
          {tickets.data?.items.length ? (
            <ul className="divide-y divide-slate-100">
              {tickets.data.items.slice(0, 3).map((x) => (
                <li key={x.id}>
                  <Link to={`/requests/${x.id}`} className="flex items-center gap-2 py-2 hover:text-brand-700">
                    <div className="min-w-0 flex-1"><div className="truncate font-medium">{x.subject}</div><div className="text-xs text-slate-500">{x.ref} · {relative(x.updated_at)}</div></div>
                    <Pill tone={x.status === "pending_student" ? "amber" : "blue"}>{x.status === "pending_student" ? "Waiting for you" : label(x.status)}</Pill>
                    <ChevronRight className="size-4 text-slate-400" aria-hidden />
                  </Link>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-slate-500">No open requests. Ask in chat first: most questions are answered straight away.</p>}
        </Card>
      </div>
    </div>
  );
}
