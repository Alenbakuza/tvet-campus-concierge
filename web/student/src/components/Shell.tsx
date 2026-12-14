import { useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Bell, BookOpen, CalendarClock, CalendarDays, FileText, GraduationCap, HandCoins, Home, Inbox, LogOut, Menu, MessageCircle, ShieldCheck, Star, Wallet, WifiOff } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router";
import { api, session, subscribe } from "../lib/api";
import { useT } from "../lib/i18n";
import { list as listOutbox, onOutboxChange, replay } from "../lib/offline";

export type Notice = { id: string; title: string; body: string; topic: string; emergency: boolean; published_at: string; read: boolean };

export function useOnline() {
  const [online, setOnline] = useState(typeof navigator === "undefined" ? true : navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  return online;
}

/** Sends queued offline writes when the connection returns (Background Sync is not available everywhere). */
function useOutboxSync(online: boolean) {
  const qc = useQueryClient();
  const [pending, setPending] = useState(0);
  useEffect(() => {
    const refresh = () => void listOutbox().then((l) => setPending(l.length));
    refresh();
    return onOutboxChange(refresh);
  }, []);
  useEffect(() => {
    if (!online) return;
    void replay(async (item) => {
      await api(item.path, { method: item.method, body: item.body, headers: { "Idempotency-Key": item.idempotencyKey } });
    }).then(({ sent }) => {
      if (sent) qc.invalidateQueries();
    });
  }, [online, qc]);
  return pending;
}

export function Shell() {
  const t = useT();
  const qc = useQueryClient();
  const online = useOnline();
  const pending = useOutboxSync(online);
  const loc = useLocation();
  const navigate = useNavigate();
  const signedIn = !!session.get();
  const notices = useQuery({ queryKey: ["notices"], queryFn: () => api<{ items: Notice[] }>("/me/notices"), enabled: signedIn, staleTime: 60_000 });
  const unread = notices.data?.items.filter((n) => !n.read).length ?? 0;
  const emergency = notices.data?.items.find((n) => n.emergency && !n.read);

  useEffect(() => {
    if (!signedIn) return;
    return subscribe(
      (type) => {
        if (type === "message") qc.invalidateQueries({ queryKey: ["chat"] });
        if (type === "notification") qc.invalidateQueries({ queryKey: ["notices"] });
        if (type === "appointment") qc.invalidateQueries({ queryKey: ["appointments"] });
        if (type === "document_request") qc.invalidateQueries({ queryKey: ["documents"] });
        if (type === "survey") qc.invalidateQueries({ queryKey: ["surveys"] });
        if (type === "ticket" || type === "notification") qc.invalidateQueries({ queryKey: ["tickets"] });
      },
      () => undefined,
    );
  }, [signedIn, qc]);

  if (!signedIn) return <Navigate to="/sign-in" replace state={{ from: loc.pathname }} />;

  const tabs = [
    { to: "/", label: t("home"), icon: Home },
    { to: "/chat", label: t("chat"), icon: MessageCircle },
    { to: "/requests", label: t("requests"), icon: Inbox },
    { to: "/bookings", label: t("bookings"), icon: CalendarDays },
    { to: "/more", label: t("more"), icon: Menu },
  ];

  // On a computer the sidebar shows every section; on a phone the bottom bar shows five and "More" holds the rest.
  const sections = [
    { items: [...tabs.slice(0, 4), { to: "/documents", label: t("documents"), icon: FileText }] },
    {
      heading: t("myStatus"),
      items: [
        { to: "/status/timetable", label: t("timetable"), icon: CalendarClock },
        { to: "/status/results", label: t("results"), icon: BookOpen },
        { to: "/status/fees", label: t("fees"), icon: Wallet },
        { to: "/status/funding", label: t("funding"), icon: HandCoins },
        { to: "/status/registration", label: t("registration"), icon: GraduationCap },
      ],
    },
    {
      heading: t("more"),
      items: [
        { to: "/notices", label: t("notices"), icon: Bell, badge: unread },
        { to: "/surveys", label: t("surveys"), icon: Star },
        { to: "/profile", label: t("profile"), icon: ShieldCheck },
      ],
    },
  ];

  return (
    <div className="flex min-h-full flex-col">
      <header className="sticky top-0 z-20 flex h-14 items-center gap-2 border-b border-slate-200 bg-white/95 px-4 backdrop-blur lg:px-6">
        <Link to="/" className="flex items-center gap-2 font-bold text-brand-700"><img src="/icon.svg" alt="" className="hidden size-7 lg:block" />{t("appName")}</Link>
        <Link to="/notices" className="relative ml-auto rounded-full p-2 hover:bg-slate-100" aria-label={`${t("notices")}${unread ? `, ${unread} unread` : ""}`}>
          <Bell className="size-5" aria-hidden />
          {unread > 0 && <span className="absolute top-1 right-1 flex size-4 items-center justify-center rounded-full bg-red-600 text-[10px] font-bold text-white">{unread}</span>}
        </Link>
      </header>
      {!online && (
        <div className="flex items-center gap-2 bg-slate-800 px-4 py-2 text-sm text-white" role="status">
          <WifiOff className="size-4" aria-hidden /> {t("offline")}
        </div>
      )}
      {pending > 0 && (
        <div className="bg-amber-100 px-4 py-2 text-sm text-amber-900" role="status">{pending} × {t("queued")}</div>
      )}
      {emergency && (
        <Link to="/notices" className="block bg-red-700 px-4 py-3 text-sm font-semibold text-white" role="alert">
          {emergency.title}: {emergency.body}
        </Link>
      )}
      <div className="flex flex-1">
        <aside className="sticky top-14 hidden h-[calc(100dvh-3.5rem)] w-64 shrink-0 flex-col overflow-y-auto border-r border-slate-200 bg-white px-3 py-4 lg:flex">
          <nav aria-label="Sections" className="flex-1 space-y-5">
            {sections.map((sec, i) => (
              <div key={i}>
                {sec.heading && <div className="mb-1 px-3 text-xs font-semibold tracking-wide text-slate-500 uppercase">{sec.heading}</div>}
                <ul className="space-y-0.5">
                  {sec.items.map((it) => (
                    <li key={it.to}>
                      <NavLink to={it.to} end={it.to === "/"}
                        className={({ isActive }) => clsx("flex items-center gap-3 rounded-lg px-3 py-2 text-sm", isActive ? "bg-brand-50 font-semibold text-brand-700" : "text-slate-700 hover:bg-slate-100")}>
                        <it.icon className="size-4" aria-hidden />
                        <span className="flex-1">{it.label}</span>
                        {"badge" in it && it.badge ? <span className="rounded-full bg-red-600 px-1.5 text-[11px] font-bold text-white">{it.badge}</span> : null}
                      </NavLink>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
          <button className="mt-4 flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-slate-600 hover:bg-slate-100"
            onClick={async () => { await session.clear(); navigate("/sign-in", { replace: true }); }}>
            <LogOut className="size-4" aria-hidden /> {t("signOut")}
          </button>
        </aside>
        <main className="min-w-0 flex-1"><Outlet /></main>
      </div>
      <nav className="pb-safe fixed inset-x-0 bottom-0 z-10 border-t border-slate-200 bg-white lg:hidden" aria-label="Main">
        <ul className="mx-auto grid max-w-2xl grid-cols-5">
          {tabs.map((tab) => (
            <li key={tab.to}>
              <NavLink to={tab.to} end={tab.to === "/"}
                className={({ isActive }) => clsx("flex min-h-14 flex-col items-center justify-center gap-0.5 text-xs", isActive ? "font-semibold text-brand-700" : "text-slate-600")}>
                <tab.icon className="size-5" aria-hidden />
                {tab.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  );
}
