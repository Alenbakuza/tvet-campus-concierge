import { useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Bell, CalendarDays, ClipboardCheck, FileCheck2, Headset, Inbox, LayoutDashboard, LogOut, Megaphone, MessageSquareText, Route, Smartphone, WifiOff } from "lucide-react";
import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { NavLink, Navigate, Outlet, useNavigate } from "react-router";
import { api, session, subscribe } from "../lib/api";
import type { Me } from "../lib/types";

type Live = { connected: boolean; lastEvent: number; alerts: { ticket_id: string; reason: string; at: number }[] };
const LiveContext = createContext<Live>({ connected: true, lastEvent: 0, alerts: [] });
export const useLive = () => useContext(LiveContext);

export function useMe() {
  return useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/me/staff"), staleTime: 60_000 });
}

const PRESENCE = [
  { v: "online", label: "Online", dot: "bg-emerald-500" },
  { v: "busy", label: "Busy", dot: "bg-amber-500" },
  { v: "away", label: "Away", dot: "bg-slate-400" },
  { v: "offline", label: "Offline", dot: "bg-slate-300" },
];

function PresenceControl({ me }: { me: Me }) {
  const qc = useQueryClient();
  const [value, setValue] = useState(me.presence);
  const current = PRESENCE.find((p) => p.v === value) ?? PRESENCE[3];
  return (
    <label className="flex items-center gap-2 text-sm text-slate-200">
      <span className={clsx("size-2.5 rounded-full", current.dot)} aria-hidden />
      <span className="sr-only">Presence</span>
      <select
        className="rounded bg-white/10 px-1.5 py-1 text-sm text-white [&>option]:text-slate-900"
        value={value}
        onChange={async (e) => {
          setValue(e.target.value);
          await api("/agents/me/presence", { method: "PUT", body: { status: e.target.value } });
          qc.invalidateQueries({ queryKey: ["me"] });
        }}
      >
        {PRESENCE.map((p) => <option key={p.v} value={p.v}>{p.label}</option>)}
      </select>
    </label>
  );
}

export function Layout() {
  const token = session.token();
  const me = useMe();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [live, setLive] = useState<Live>({ connected: true, lastEvent: Date.now(), alerts: [] });

  useEffect(() => {
    if (!token) return;
    return subscribe(
      "/desk/stream",
      (type, data) => {
        setLive((l) => ({
          ...l,
          lastEvent: Date.now(),
          alerts: type === "supervisor.alert" ? [{ ticket_id: String(data.ticket_id), reason: String(data.reason), at: Date.now() }, ...l.alerts].slice(0, 5) : l.alerts,
        }));
        qc.invalidateQueries({ queryKey: ["tickets"] });
        qc.invalidateQueries({ queryKey: ["queues"] });
        if (data.ticket_id) qc.invalidateQueries({ queryKey: ["ticket", String(data.ticket_id)] });
      },
      (connected) => setLive((l) => ({ ...l, connected })),
    );
  }, [token, qc]);

  if (!token) return <Navigate to="/login" replace />;
  const roles = me.data?.roles ?? session.user()?.roles ?? [];
  const links = navFor(roles);

  return (
    <LiveContext.Provider value={live}>
      <div className="flex h-full flex-col">
        <header className="flex h-12 shrink-0 items-center gap-4 bg-brand-700 px-4 text-white shadow-sm">
          <div className="flex items-center gap-2 font-semibold"><Headset className="size-5" aria-hidden /> Service desk</div>
          <nav className="scroll-thin flex min-w-0 items-center gap-1 overflow-x-auto" aria-label="Main">
            {links.filter((l) => l.show).map((l) => (
              <NavLink key={l.to} to={l.to} end={l.to === "/"}
                className={({ isActive }) => clsx("flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded px-2.5 py-1.5 text-sm", isActive ? "bg-white/15 text-white" : "text-slate-200 hover:bg-white/10")}>
                <l.icon className="size-4" aria-hidden />{l.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-4">
            {live.alerts.length > 0 && (
              <button className="flex items-center gap-1 rounded bg-red-600 px-2 py-1 text-xs font-medium" onClick={() => nav(`/tickets/${live.alerts[0].ticket_id}`)}>
                <Bell className="size-3.5" aria-hidden /> {label(live.alerts[0].reason)} alert
              </button>
            )}
            {me.data && <PresenceControl me={me.data} />}
            <span className="text-sm text-slate-300">{me.data?.name ?? session.user()?.name}</span>
            <button className="text-slate-300 hover:text-white" title="Sign out" onClick={() => { session.clear(); nav("/login"); }}>
              <LogOut className="size-4" aria-label="Sign out" />
            </button>
          </div>
        </header>
        {!live.connected && (
          <div className="flex items-center gap-2 bg-amber-100 px-4 py-1.5 text-sm text-amber-900" role="status">
            <WifiOff className="size-4" aria-hidden /> Live updates are disconnected. Reconnecting…
            <button className="ml-2 underline" onClick={() => qc.invalidateQueries()}>Refresh now</button>
          </div>
        )}
        <main className="min-h-0 flex-1"><Outlet /></main>
      </div>
    </LiveContext.Provider>
  );
}

const has = (roles: string[], any: string) => any.split(" ").some((r) => roles.includes(r));

/** Navigation by role, matching the server's policies (shared/authz.py). */
function navFor(roles: string[]) {
  const desk = has(roles, "agent supervisor");
  const sup = has(roles, "supervisor administrator");
  return [
    { to: "/", label: "Inbox", icon: Inbox, show: desk },
    { to: "/wallboard", label: "Wallboard", icon: LayoutDashboard, show: sup },
    { to: "/routing", label: "Routing", icon: Route, show: sup },
    { to: "/canned", label: "Canned replies", icon: MessageSquareText, show: desk },
    { to: "/appointments", label: "Appointments", icon: CalendarDays, show: has(roles, "agent supervisor appointment_officer") },
    { to: "/documents", label: "Documents", icon: FileCheck2, show: has(roles, "document_officer") },
    { to: "/broadcasts", label: "Broadcasts", icon: Megaphone, show: has(roles, "communications_officer supervisor") },
    { to: "/surveys", label: "Surveys", icon: ClipboardCheck, show: has(roles, "communications_officer knowledge_manager supervisor") },
    { to: "/simulator", label: "Phone simulator", icon: Smartphone, show: true },
  ];
}

/** The inbox is for desk staff; officers land on their own first page instead. */
export function HomeRedirect({ children }: { children: ReactNode }) {
  const me = useMe();
  const roles = me.data?.roles ?? session.user()?.roles ?? [];
  if (has(roles, "agent supervisor")) return <>{children}</>;
  const first = navFor(roles).find((l) => l.show && l.to !== "/");
  return <Navigate to={first?.to ?? "/simulator"} replace />;
}

function label(s: string) {
  return s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}
