import { useQuery } from "@tanstack/react-query";
import { clsx } from "clsx";
import { AlertTriangle, Clock, HeartPulse, Users } from "lucide-react";
import { ErrorNote, Spinner } from "../components/ui";
import { useLive } from "../components/Layout";
import { api } from "../lib/api";
import { duration, time } from "../lib/format";
import type { QueueMetrics } from "../lib/types";

type Live = { at: string; queues: QueueMetrics[]; agents: { id: string; name: string; status: string; load: number }[] };

/** A-04 supervisor wallboard: refreshed by desk events, and every 30 seconds as a fallback. */
export function Wallboard() {
  const live = useLive();
  const q = useQuery({ queryKey: ["queues", "live"], queryFn: () => api<Live>("/queues/live"), refetchInterval: 30_000 });
  if (q.isLoading) return <Spinner label="Loading wallboard" />;
  if (q.error) return <div className="p-6"><ErrorNote error={q.error} onRetry={() => q.refetch()} /></div>;
  const d = q.data!;
  const sum = (k: keyof QueueMetrics) => d.queues.reduce((a, x) => a + (x[k] as number), 0);
  const oldest = Math.max(0, ...d.queues.map((x) => x.oldest_wait_minutes));
  const online = d.agents.filter((a) => a.status === "online").length;
  const tiles = [
    { label: "Waiting", value: sum("waiting"), icon: Users, tone: sum("waiting") > 10 ? "amber" : "slate" },
    { label: "Longest wait", value: duration(oldest), icon: Clock, tone: oldest > 30 ? "amber" : "slate" },
    { label: "At risk", value: sum("at_risk"), icon: AlertTriangle, tone: sum("at_risk") ? "amber" : "slate" },
    { label: "Breached", value: sum("breached"), icon: AlertTriangle, tone: sum("breached") ? "red" : "slate" },
    { label: "Welfare open", value: sum("welfare"), icon: HeartPulse, tone: sum("welfare") ? "red" : "slate" },
    { label: "Agents online", value: `${online} / ${d.agents.length}`, icon: Users, tone: online ? "green" : "red" },
  ] as const;
  const maxOpen = Math.max(1, ...d.queues.map((x) => x.open));

  return (
    <div className="scroll-thin h-full overflow-y-auto p-6">
      <div className="mb-4 flex items-baseline gap-3">
        <h1 className="text-xl font-semibold">Wallboard</h1>
        <span className="text-sm text-slate-500">Updated {time(d.at)}{live.connected ? " · live" : " · reconnecting"}</span>
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {tiles.map((t) => (
          <div key={t.label} className={clsx("rounded-lg p-4 ring-1",
            t.tone === "red" && "bg-red-50 ring-red-200", t.tone === "amber" && "bg-amber-50 ring-amber-200",
            t.tone === "green" && "bg-emerald-50 ring-emerald-200", t.tone === "slate" && "bg-white ring-slate-200")}>
            <div className="flex items-center gap-1.5 text-xs font-medium text-slate-600"><t.icon className="size-3.5" aria-hidden />{t.label}</div>
            <div className="mt-1 text-3xl font-semibold tabular-nums">{t.value}</div>
          </div>
        ))}
      </div>

      <h2 className="mt-8 mb-2 font-semibold">Queues</h2>
      <div className="overflow-x-auto rounded-lg bg-white ring-1 ring-slate-200">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr><th className="p-2">Queue</th><th className="p-2">Load</th><th className="p-2 text-right">Waiting</th><th className="p-2 text-right">Open</th>
              <th className="p-2 text-right">Oldest wait</th><th className="p-2 text-right">At risk</th><th className="p-2 text-right">Breached</th><th className="p-2">Agents</th><th className="p-2">Hours</th></tr>
          </thead>
          <tbody>
            {d.queues.map((x) => (
              <tr key={x.id} className="border-t border-slate-100">
                <td className="p-2 font-medium">{x.name}</td>
                <td className="w-40 p-2">
                  <div className="h-2 rounded bg-slate-100" aria-hidden>
                    <div className={clsx("h-2 rounded", x.breached ? "bg-red-500" : x.at_risk ? "bg-amber-500" : "bg-brand-500")} style={{ width: `${(x.open / maxOpen) * 100}%` }} />
                  </div>
                </td>
                <td className="p-2 text-right tabular-nums">{x.waiting}</td>
                <td className="p-2 text-right tabular-nums">{x.open}</td>
                <td className="p-2 text-right tabular-nums">{duration(x.oldest_wait_minutes)}</td>
                <td className={clsx("p-2 text-right tabular-nums", x.at_risk > 0 && "font-semibold text-amber-700")}>{x.at_risk}</td>
                <td className={clsx("p-2 text-right tabular-nums", x.breached > 0 && "font-semibold text-red-700")}>{x.breached}</td>
                <td className="p-2 text-xs">{x.agents.online} online · {x.agents.busy} busy · {x.agents.away} away</td>
                <td className="p-2 text-xs">{x.open_now ? "Open" : <span className="text-slate-500">Closed</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2 className="mt-8 mb-2 font-semibold">Agents</h2>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-6">
        {d.agents.map((a) => (
          <div key={a.id} className="flex items-center gap-2 rounded-md bg-white p-2 text-sm ring-1 ring-slate-200">
            <span className={clsx("size-2.5 shrink-0 rounded-full", a.status === "online" ? "bg-emerald-500" : a.status === "busy" ? "bg-amber-500" : a.status === "away" ? "bg-slate-400" : "bg-slate-200")} aria-hidden />
            <span className="min-w-0 flex-1 truncate">{a.name}</span>
            <span className="text-xs text-slate-500" title="Open tickets assigned">{a.load} open</span>
            <span className="sr-only">{a.status}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
