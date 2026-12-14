import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { AlertTriangle, ArrowDownToLine, HeartPulse, Search, UserCheck } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useMe } from "../components/Layout";
import { Badge, Button, ChannelIcon, Empty, ErrorNote, PriorityBadge, SlaChip, Spinner, StatusBadge, inputCls } from "../components/ui";
import { api, ApiError } from "../lib/api";
import { label, relative } from "../lib/format";
import type { QueueMetrics, TicketDetail, TicketRow } from "../lib/types";

const VIEWS = [
  { id: "unassigned", label: "Unassigned", q: { status: "new,open", assignee: "none" } },
  { id: "mine", label: "Mine", q: { status: "open", assignee: "me" } },
  { id: "open", label: "All open", q: { status: "open" } },
  { id: "risk", label: "SLA at risk", q: { sla_risk: "true" } },
  { id: "pending", label: "Waiting for student", q: { status: "pending_student" } },
  { id: "resolved", label: "Resolved", q: { status: "resolved,closed" } },
] as const;

export function Inbox() {
  const [params, setParams] = useSearchParams();
  const view = params.get("view") ?? "unassigned";
  const queue = params.get("queue") ?? "";
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [selected, setSelected] = useState<string | null>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const me = useMe();
  const nav = useNavigate();
  const qc = useQueryClient();
  const isSup = me.data?.roles.includes("supervisor") ?? false;

  const queues = useQuery({ queryKey: ["queues", "mine"], queryFn: () => api<{ queues: QueueMetrics[] }>("/queues/mine"), refetchInterval: 30_000 });
  const v = VIEWS.find((x) => x.id === view) ?? VIEWS[0];
  const query = { ...v.q, queue: queue || undefined, q: params.get("q") || undefined, sort: params.get("q") ? "newest" : "sla", limit: 100 };
  const tickets = useQuery({ queryKey: ["tickets", query], queryFn: () => api<{ items: TicketRow[] }>("/tickets", { query }) });

  // The list never jumps while the user is scrolling: updates arriving mid-scroll wait behind a banner.
  const listRef = useRef<HTMLDivElement>(null);
  const [shown, setShown] = useState<TicketRow[] | null>(null);
  const [pending, setPending] = useState(false);
  useEffect(() => {
    if (!tickets.data) return;
    const scrolled = (listRef.current?.scrollTop ?? 0) > 8;
    if (shown && scrolled) setPending(true);
    else { setShown(tickets.data.items); setPending(false); }
  }, [tickets.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const rows = shown ?? tickets.data?.items ?? [];

  const acceptNext = useMutation({
    mutationFn: () => api<{ id: string; ref: string } | null>("/tickets/accept-next", { method: "POST" }),
    onSuccess: (t) => { qc.invalidateQueries({ queryKey: ["tickets"] }); if (t) nav(`/tickets/${t.id}`); },
  });

  const totals = useMemo(() => (queues.data?.queues ?? []).reduce((a, q) => ({ waiting: a.waiting + q.waiting, risk: a.risk + q.at_risk + q.breached }), { waiting: 0, risk: 0 }), [queues.data]);

  return (
    <div className="grid h-full grid-cols-[15rem_minmax(0,1fr)] lg:grid-cols-[15rem_minmax(0,1fr)_24rem]">
      {/* Left: views and queues */}
      <aside className="scroll-thin overflow-y-auto border-r border-slate-200 bg-white p-3" aria-label="Views and queues">
        <Button className="mb-3 w-full" onClick={() => acceptNext.mutate()} disabled={acceptNext.isPending}>
          <UserCheck className="size-4" aria-hidden /> Accept next
        </Button>
        {acceptNext.data === null && <p className="mb-2 text-xs text-slate-500">Nothing waiting in your queues.</p>}
        <h2 className="mb-1 px-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Views</h2>
        <ul className="mb-4 space-y-0.5">
          {VIEWS.map((x) => (
            <li key={x.id}>
              <button onClick={() => setParams((p) => { p.set("view", x.id); p.delete("q"); return p; })}
                className={clsx("flex w-full items-center justify-between rounded px-2 py-1.5 text-left text-sm", view === x.id ? "bg-brand-50 font-medium text-brand-700" : "hover:bg-slate-100")}>
                {x.label}
                {x.id === "unassigned" && totals.waiting > 0 && <Badge tone="violet">{totals.waiting}</Badge>}
                {x.id === "risk" && totals.risk > 0 && <Badge tone="red">{totals.risk}</Badge>}
              </button>
            </li>
          ))}
        </ul>
        <h2 className="mb-1 px-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Queues</h2>
        {queues.isLoading && <Spinner />}
        <ul className="space-y-0.5">
          <li>
            <button onClick={() => setParams((p) => { p.delete("queue"); return p; })}
              className={clsx("w-full rounded px-2 py-1.5 text-left text-sm", !queue ? "bg-slate-100 font-medium" : "hover:bg-slate-100")}>All my queues</button>
          </li>
          {queues.data?.queues.map((q) => (
            <li key={q.id}>
              <button onClick={() => setParams((p) => { p.set("queue", q.id); return p; })}
                className={clsx("w-full rounded px-2 py-1.5 text-left text-sm", queue === q.id ? "bg-slate-100 font-medium" : "hover:bg-slate-100")}>
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate">{q.name}</span>
                  <span className="text-xs text-slate-500">{q.waiting}</span>
                </div>
                {(q.at_risk > 0 || q.breached > 0) && (
                  <div className="mt-0.5 flex gap-1">
                    {q.breached > 0 && <Badge tone="red"><AlertTriangle className="size-3" aria-hidden />{q.breached} breached</Badge>}
                    {q.at_risk > 0 && <Badge tone="amber">{q.at_risk} at risk</Badge>}
                  </div>
                )}
              </button>
            </li>
          ))}
        </ul>
      </aside>

      {/* Centre: list */}
      <section className="flex min-h-0 flex-col bg-white" aria-label="Tickets">
        <div className="flex items-center gap-2 border-b border-slate-200 p-3">
          <form className="relative flex-1" onSubmit={(e) => { e.preventDefault(); setParams((p) => { search ? p.set("q", search) : p.delete("q"); return p; }); }}>
            <Search className="absolute left-2 top-2 size-4 text-slate-400" aria-hidden />
            <input className={clsx(inputCls, "pl-8")} placeholder="Search by reference or subject" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search tickets" />
          </form>
          {isSup && checked.size > 0 && <BulkBar ids={[...checked]} onDone={() => setChecked(new Set())} />}
        </div>
        {pending && (
          <button className="flex items-center justify-center gap-1 bg-brand-50 py-1.5 text-sm text-brand-700" onClick={() => { setShown(tickets.data?.items ?? []); setPending(false); listRef.current?.scrollTo({ top: 0 }); }}>
            <ArrowDownToLine className="size-4" aria-hidden /> New updates. Show them
          </button>
        )}
        <div ref={listRef} className="scroll-thin min-h-0 flex-1 overflow-y-auto">
          {tickets.isLoading && <Spinner />}
          {tickets.error && <ErrorNote error={tickets.error} onRetry={() => tickets.refetch()} />}
          {tickets.data && rows.length === 0 && <Empty title="Nothing waiting">New requests appear here as they arrive.</Empty>}
          <ul className="divide-y divide-slate-100">
            {rows.map((t) => (
              <li key={t.id}>
                <div
                  role="button" tabIndex={0}
                  onClick={() => setSelected(t.id)} onDoubleClick={() => nav(`/tickets/${t.id}`)}
                  onKeyDown={(e) => { if (e.key === "Enter") nav(`/tickets/${t.id}`); if (e.key === " ") { e.preventDefault(); setSelected(t.id); } }}
                  className={clsx("flex cursor-pointer gap-3 px-3 py-2.5 hover:bg-slate-50", selected === t.id && "bg-brand-50/60", t.welfare && "border-l-4 border-red-500")}>
                  {isSup && (
                    <input type="checkbox" aria-label={`Select ${t.ref}`} className="mt-1" checked={checked.has(t.id)} onClick={(e) => e.stopPropagation()}
                      onChange={(e) => setChecked((s) => { const n = new Set(s); if (e.target.checked) n.add(t.id); else n.delete(t.id); return n; })} />
                  )}
                  <ChannelIcon channel={t.source === "handover" ? "whatsapp" : t.source} className="mt-0.5" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs text-slate-500">{t.ref}</span>
                      {t.welfare && <Badge tone="red"><HeartPulse className="size-3" aria-hidden />Welfare</Badge>}
                      <span className="ml-auto text-xs text-slate-500">{relative(t.created_at)}</span>
                    </div>
                    <div className="truncate text-sm font-medium">{t.subject}</div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-slate-600">
                      <span>{t.student ?? "Unverified contact"}</span>
                      <span aria-hidden>·</span>
                      <span>{t.queue}</span>
                      <PriorityBadge priority={t.priority} />
                      <StatusBadge status={t.status} />
                      <SlaChip sla={t.sla} compact />
                      <span className="ml-auto">{t.assignee ?? "Unassigned"}</span>
                    </div>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* Right: preview */}
      <aside className="hidden min-h-0 border-l border-slate-200 bg-slate-50 lg:block" aria-label="Preview">
        {selected ? <Preview id={selected} /> : <Empty title="Select a ticket">Click once to preview, double-click or press Enter to open.</Empty>}
      </aside>
    </div>
  );
}

function Preview({ id }: { id: string }) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const t = useQuery({ queryKey: ["ticket", id], queryFn: () => api<TicketDetail>(`/tickets/${id}`) });
  const accept = useMutation({
    mutationFn: () => api(`/tickets/${id}/accept`, { method: "POST" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["tickets"] }); nav(`/tickets/${id}`); },
  });
  if (t.isLoading) return <Spinner />;
  if (t.error) return <ErrorNote error={t.error} />;
  const d = t.data!;
  const last = d.messages.filter((m) => m.visibility === "public").slice(-4);
  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-slate-200 bg-white p-4">
        <div className="font-mono text-xs text-slate-500">{d.ref}</div>
        <h2 className="font-semibold">{d.subject}</h2>
        <div className="mt-2 flex flex-wrap gap-1.5"><PriorityBadge priority={d.priority} /><StatusBadge status={d.status} /><SlaChip sla={d.sla} /></div>
        {d.lock && <p className="mt-2 text-xs text-amber-800">{d.lock.name || "Another agent"} is working on this ticket.</p>}
        <div className="mt-3 flex gap-2">
          <Button size="sm" onClick={() => accept.mutate()} disabled={accept.isPending}>Accept</Button>
          <Link to={`/tickets/${id}`}><Button size="sm" variant="secondary">Open</Button></Link>
        </div>
        {accept.error && <p className="mt-2 text-xs text-red-700">{(accept.error as ApiError).message}</p>}
      </div>
      <div className="scroll-thin min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
        {d.summary && (
          <div className="rounded-md border border-violet-200 bg-violet-50 p-3 text-sm">
            <div className="mb-1 text-xs font-semibold text-violet-800">Summary (machine generated)</div>
            <p className="whitespace-pre-line text-slate-800">{d.summary}</p>
          </div>
        )}
        {last.map((m) => (
          <div key={m.id} className={clsx("rounded-md p-2.5 text-sm", m.author_type === "student" ? "bg-white ring-1 ring-slate-200" : "bg-brand-50")}>
            <div className="mb-0.5 text-xs text-slate-500">{m.author_type === "student" ? "Student" : m.author ?? label(m.author_type)} · {relative(m.created_at)}</div>
            <p className="whitespace-pre-line">{m.body}</p>
          </div>
        ))}
        {last.length === 0 && !d.summary && <p className="text-sm text-slate-500">No messages yet.</p>}
      </div>
    </div>
  );
}

function BulkBar({ ids, onDone }: { ids: string[]; onDone: () => void }) {
  const qc = useQueryClient();
  const [result, setResult] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: (changes: Record<string, string>) => api<{ succeeded: string[]; failed: { id: string; message: string }[] }>("/tickets/bulk", { method: "POST", body: { ticket_ids: ids, changes } }),
    onSuccess: (r) => { setResult(`${r.succeeded.length} updated${r.failed.length ? `, ${r.failed.length} failed` : ""}`); qc.invalidateQueries({ queryKey: ["tickets"] }); onDone(); },
  });
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="text-slate-600">{ids.length} selected</span>
      <select className={clsx(inputCls, "w-auto")} defaultValue="" aria-label="Set priority" onChange={(e) => e.target.value && run.mutate({ priority: e.target.value })}>
        <option value="" disabled>Set priority</option>
        {["low", "normal", "high", "urgent"].map((p) => <option key={p} value={p}>{label(p)}</option>)}
      </select>
      {result && <span className="text-xs text-slate-500" role="status">{result}</span>}
    </div>
  );
}
