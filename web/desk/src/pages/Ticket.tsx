import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import {
  AlertTriangle, BookOpen, ChevronDown, ChevronRight, Eye, EyeOff, History, Link2, Lock, Send, ShieldCheck, Sparkles, StickyNote, UserRound,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "../components/Layout";
import { Badge, Button, ChannelIcon, Empty, ErrorNote, Field, PriorityBadge, SlaChip, Spinner, StatusBadge, inputCls } from "../components/ui";
import { api, ApiError, subscribe } from "../lib/api";
import { channelName, dateTime, label, money, relative, time } from "../lib/format";
import type { ConversationView, TicketDetail } from "../lib/types";

type Queues = { items: { id: string; name: string; members: { id: string; name: string }[] }[]; categories: string[]; resolution_codes: string[] };

export function Ticket() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const me = useMe();
  const t = useQuery({ queryKey: ["ticket", id], queryFn: () => api<TicketDetail>(`/tickets/${id}`) });
  const convId = t.data?.conversation_id;
  const conv = useQuery({ queryKey: ["conversation", convId], queryFn: () => api<ConversationView>(`/conversations/${convId}`), enabled: !!convId });
  const queues = useQuery({ queryKey: ["queues", "config"], queryFn: () => api<Queues>("/queues"), staleTime: 300_000 });

  // Ticket-specific live events: new messages and the soft lock holder.
  useEffect(() => {
    if (!id) return;
    return subscribe(`/desk/stream?ticket=${id}`, (type, data) => {
      if (data.ticket_id === id || type === "lock" || type === "message") {
        qc.invalidateQueries({ queryKey: ["ticket", id] });
        if (convId) qc.invalidateQueries({ queryKey: ["conversation", convId] });
      }
    }, () => undefined);
  }, [id, convId, qc]);

  if (t.isLoading) return <Spinner label="Loading ticket" />;
  if (t.error) {
    const e = t.error as ApiError;
    return <div className="p-6"><ErrorNote error={e.status === 404 ? new Error("Ticket not found.") : e.status === 403 ? new Error("You do not have access to this ticket. It belongs to a queue you are not in.") : e} /><Link className="ml-4 text-sm underline" to="/">Back to inbox</Link></div>;
  }
  const d = t.data!;
  const lockedByOther = d.lock && d.lock.id !== me.data?.id;

  return (
    <div className="grid h-full grid-cols-1 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <section className="flex min-h-0 flex-col bg-white">
        <Header d={d} queues={queues.data} />
        {lockedByOther && (
          <div className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900" role="status">
            <Lock className="size-4" aria-hidden /> {d.lock!.name || "Another agent"} is replying to this ticket. You can read it; sending will warn you first.
          </div>
        )}
        <Transcript d={d} conv={conv.data} convLoading={conv.isLoading} />
        <Composer d={d} conv={conv.data} lockedBy={lockedByOther ? d.lock : null} codes={queues.data?.resolution_codes ?? []} />
      </section>
      <aside className="scroll-thin hidden min-h-0 overflow-y-auto border-l border-slate-200 bg-slate-50 lg:block" aria-label="Context">
        <Panel title="Student" icon={UserRound} defaultOpen><StudentPanel d={d} /></Panel>
        <Panel title="Knowledge" icon={BookOpen} defaultOpen><KnowledgePanel ticketId={d.id} /></Panel>
        <Panel title="History" icon={History}><HistoryPanel d={d} /></Panel>
        <Panel title="Related" icon={Link2}><RelatedPanel d={d} /></Panel>
      </aside>
    </div>
  );
}

function Header({ d, queues }: { d: TicketDetail; queues?: Queues }) {
  const qc = useQueryClient();
  const me = useMe();
  const [conflict, setConflict] = useState(false);
  const [resolving, setResolving] = useState(false);
  const patch = useMutation({
    mutationFn: (changes: Record<string, unknown>) => api(`/tickets/${d.id}`, { method: "PATCH", body: changes, headers: { "If-Match": `"${d.row_version}"` } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["ticket", d.id] }); qc.invalidateQueries({ queryKey: ["tickets"] }); },
    onError: (e) => { if (e instanceof ApiError && e.code === "PRECONDITION_FAILED") setConflict(true); },
  });
  const watch = useMutation({
    mutationFn: () => api(`/tickets/${d.id}/watch`, { method: "PUT", query: { on: !d.watching } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ticket", d.id] }),
  });
  const queue = queues?.items.find((q) => q.id === d.queue_id);
  const closed = d.status === "closed";
  return (
    <div className="border-b border-slate-200 p-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-xs text-slate-500">
            <Link to="/" className="hover:underline">Inbox</Link><ChevronRight className="size-3" aria-hidden /><span className="font-mono">{d.ref}</span>
            {d.welfare && <Badge tone="red">Welfare</Badge>}
          </div>
          <h1 className="truncate text-lg font-semibold">{d.subject}</h1>
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
            <StatusBadge status={d.status} /><PriorityBadge priority={d.priority} /><SlaChip sla={d.sla} />
            <span className="text-slate-500">Created {dateTime(d.created_at)} via {label(d.source)}</span>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="ghost" onClick={() => watch.mutate()} title={d.watching ? "Stop watching" : "Watch"}>
            {d.watching ? <EyeOff className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />}{d.watching ? "Watching" : "Watch"}
          </Button>
          {d.assignee_id !== me.data?.id && !closed && <Button size="sm" variant="secondary" onClick={() => patch.mutate({ assignee_id: me.data?.id })}>Assign to me</Button>}
          {!["resolved", "closed"].includes(d.status) && <Button size="sm" onClick={() => setResolving(true)}>Resolve</Button>}
        </div>
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-5">
        <Select label="Status" value={d.status} disabled={closed} onChange={(v) => (v === "resolved" ? setResolving(true) : patch.mutate({ status: v }))}
          options={["new", "open", "pending_student", "pending_internal", "on_hold", "resolved"].map((s) => [s, label(s)])} />
        <Select label="Priority" value={d.priority} disabled={closed} onChange={(v) => patch.mutate({ priority: v })} options={["low", "normal", "high", "urgent"].map((s) => [s, label(s)])} />
        <Select label="Category" value={d.category} disabled={closed} onChange={(v) => patch.mutate({ category: v })} options={(queues?.categories ?? [d.category]).map((s) => [s, label(s)])} />
        <Select label="Queue" value={d.queue_id} disabled={closed} onChange={(v) => patch.mutate({ queue_id: v })} options={(queues?.items ?? []).map((q) => [q.id, q.name])} />
        <Select label="Assignee" value={d.assignee_id ?? ""} disabled={closed} onChange={(v) => patch.mutate({ assignee_id: v || null })}
          options={[["", "Unassigned"], ...(queue?.members ?? []).map((m) => [m.id, m.name] as [string, string])]} />
      </div>
      {patch.error && !conflict && <p className="mt-2 text-sm text-red-700" role="alert">{(patch.error as Error).message}</p>}
      {conflict && (
        <div className="mt-2 flex items-center gap-2 rounded border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900" role="alert">
          <AlertTriangle className="size-4" aria-hidden /> Someone else changed this ticket. Reload to see their change, then try again.
          <Button size="sm" variant="secondary" onClick={() => { setConflict(false); qc.invalidateQueries({ queryKey: ["ticket", d.id] }); }}>Reload</Button>
        </div>
      )}
      {resolving && <ResolveDialog d={d} codes={queues?.resolution_codes ?? []} onClose={() => setResolving(false)} />}
    </div>
  );
}

function Select({ label: text, value, options, onChange, disabled }: { label: string; value: string; options: [string, string][]; onChange: (v: string) => void; disabled?: boolean }) {
  return (
    <label className="text-xs text-slate-500">
      {text}
      <select className={clsx(inputCls, "mt-0.5")} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );
}

function ResolveDialog({ d, codes, onClose }: { d: TicketDetail; codes: string[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [code, setCode] = useState("");
  const resolve = useMutation({
    mutationFn: () => api(`/tickets/${d.id}`, { method: "PATCH", body: { status: "resolved", resolution_code: code }, headers: { "If-Match": `"${d.row_version}"` } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["ticket", d.id] }); qc.invalidateQueries({ queryKey: ["tickets"] }); onClose(); },
  });
  return (
    <div className="fixed inset-0 z-20 flex items-center justify-center bg-slate-900/40 p-4" role="dialog" aria-modal="true" aria-labelledby="resolve-title">
      <div className="w-full max-w-sm rounded-lg bg-white p-5 shadow-xl">
        <h2 id="resolve-title" className="mb-3 font-semibold">Resolve {d.ref}</h2>
        <Field label="Resolution code" hint="Required. The student is asked to rate the help.">
          <select className={inputCls} value={code} onChange={(e) => setCode(e.target.value)} autoFocus>
            <option value="">Choose…</option>
            {codes.map((c) => <option key={c} value={c}>{label(c)}</option>)}
          </select>
        </Field>
        {resolve.error && <p className="mt-2 text-sm text-red-700">{(resolve.error as Error).message}</p>}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button disabled={!code || resolve.isPending} onClick={() => resolve.mutate()}>Resolve</Button>
        </div>
      </div>
    </div>
  );
}

function Transcript({ d, conv, convLoading }: { d: TicketDetail; conv?: ConversationView; convLoading: boolean }) {
  const end = useRef<HTMLDivElement>(null);
  type Item = { key: string; at: string; who: string; side: "student" | "staff" | "bot" | "note" | "system"; body: string; channel?: string | null; extra?: React.ReactNode };
  const items: Item[] = [];
  if (conv) {
    for (const m of conv.messages) {
      const side = m.direction === "in" ? "student" : m.sender_type === "agent" ? "staff" : m.sender_type === "bot" ? "bot" : "system";
      items.push({
        key: m.id, at: m.sent_at, side, channel: m.channel,
        who: m.direction === "in" ? "Student" : m.sender_type === "agent" ? m.sender ?? "Agent" : m.sender_type === "bot" ? "Bot" : "System",
        body: m.body ?? (m.meta.template_code ? `[Template: ${m.meta.template_code}]` : "[attachment]"),
        extra: (
          <>
            {m.meta.options && m.meta.options.length > 0 && <div className="mt-1 flex flex-wrap gap-1">{m.meta.options.map((o) => <span key={o.id} className="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-xs">{o.title}</span>)}</div>}
            {m.direction === "out" && <div className="mt-1 text-[11px] text-slate-500">{label(m.status)}{m.meta.fallback ? " · sent by SMS fallback" : ""}</div>}
          </>
        ),
      });
    }
  } else {
    for (const m of d.messages.filter((x) => x.visibility === "public")) {
      items.push({ key: m.id, at: m.created_at, side: m.author_type === "student" ? "student" : "staff", who: m.author_type === "student" ? "Student" : m.author ?? "Agent", body: m.body, channel: m.channel });
    }
  }
  for (const m of d.messages.filter((x) => x.visibility === "internal")) {
    items.push({ key: m.id, at: m.created_at, side: "note", who: `Internal note · ${m.author ?? "Agent"}`, body: m.body });
  }
  items.sort((a, b) => a.at.localeCompare(b.at));
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [items.length]);

  return (
    <div className="scroll-thin min-h-0 flex-1 space-y-3 overflow-y-auto bg-slate-50 p-4" aria-live="polite">
      {d.summary && (
        <div className="rounded-md border border-violet-200 bg-violet-50 p-3 text-sm">
          <div className="mb-1 flex items-center gap-1 text-xs font-semibold text-violet-800"><Sparkles className="size-3.5" aria-hidden /> Bot summary (machine generated, check before relying on it)</div>
          <p className="whitespace-pre-line">{d.summary}</p>
        </div>
      )}
      {convLoading && <Spinner label="Loading conversation" />}
      {items.length === 0 && !convLoading && <Empty title="No messages yet" />}
      {items.map((m) => (
        <div key={m.key} className={clsx("flex", m.side === "student" ? "justify-start" : "justify-end")}>
          <div className={clsx("max-w-[80%] rounded-lg px-3 py-2 text-sm shadow-sm",
            m.side === "student" && "bg-white ring-1 ring-slate-200",
            m.side === "staff" && "bg-brand-600 text-white",
            m.side === "bot" && "bg-slate-200",
            m.side === "system" && "bg-slate-100 text-slate-600",
            m.side === "note" && "border border-dashed border-amber-400 bg-amber-50")}>
            <div className={clsx("mb-0.5 flex items-center gap-1 text-[11px]", m.side === "staff" ? "text-blue-100" : "text-slate-500")}>
              {m.channel && <ChannelIcon channel={m.channel} className="size-3" />}{m.who} · {time(m.at)}
            </div>
            <p className="whitespace-pre-line break-words">{m.body}</p>
            {m.extra}
          </div>
        </div>
      ))}
      <div ref={end} />
    </div>
  );
}

type Template = { code: string; language: string; body: string; params: string[] };

function Composer({ d, conv, lockedBy, codes }: { d: TicketDetail; conv?: ConversationView; lockedBy: { name: string } | null; codes: string[] }) {
  const qc = useQueryClient();
  const [mode, setMode] = useState<"public" | "internal">("public");
  const [body, setBody] = useState("");
  const [after, setAfter] = useState("");
  const [template, setTemplate] = useState<Template | null>(null);
  const [params, setParams] = useState<string[]>([]);
  const [confirmLock, setConfirmLock] = useState(false);
  const lockTimer = useRef(0);
  const windowClosed = conv?.channel === "whatsapp" && !conv.window_open;
  const needsTemplate = mode === "public" && windowClosed;
  const templates = useQuery({ queryKey: ["templates", conv?.language], queryFn: () => api<{ items: Template[] }>("/templates", { query: { language: conv?.language ?? "en" } }), enabled: needsTemplate });
  const limit = conv?.channel === "sms" ? 1000 : conv?.channel === "whatsapp" ? 1000 : 4000;

  // Soft lock (FR-CC-TK-08): the first agent to type holds it for 60 seconds, renewed while typing.
  const touchLock = useCallback(() => {
    const now = Date.now();
    if (now - lockTimer.current < 30_000) return;
    lockTimer.current = now;
    api(`/tickets/${d.id}/lock`, { method: "POST" }).catch(() => qc.invalidateQueries({ queryKey: ["ticket", d.id] }));
  }, [d.id, qc]);

  useEffect(() => {
    const onInsert = (e: Event) => { setMode("public"); setBody((b) => (b ? `${b}\n\n` : "") + (e as CustomEvent<string>).detail); };
    window.addEventListener("desk:insert", onInsert);
    return () => window.removeEventListener("desk:insert", onInsert);
  }, []);

  const send = useMutation({
    mutationFn: (ignoreLock: boolean) => api(`/tickets/${d.id}/messages`, {
      method: "POST",
      body: needsTemplate && template
        ? { body: "", visibility: "public", template_code: template.code, template_params: params, set_status: after || null, ignore_lock: ignoreLock }
        : { body, visibility: mode, set_status: after || null, ignore_lock: ignoreLock, article_ids: (window as unknown as { __cite?: string[] }).__cite ?? [] },
    }),
    onSuccess: () => {
      setBody(""); setAfter(""); setTemplate(null); setParams([]); setConfirmLock(false);
      (window as unknown as { __cite?: string[] }).__cite = [];
      qc.invalidateQueries({ queryKey: ["ticket", d.id] });
      if (conv) qc.invalidateQueries({ queryKey: ["conversation", conv.id] });
      api(`/tickets/${d.id}/lock`, { method: "DELETE" }).catch(() => undefined);
    },
    onError: (e) => { if (e instanceof ApiError && e.code === "TICKET_LOCKED") setConfirmLock(true); },
  });

  if (d.status === "closed") return <div className="border-t border-slate-200 p-4 text-sm text-slate-500">This ticket is closed and locked for edits.</div>;
  const canSend = needsTemplate ? !!template && params.every((p) => p.trim()) : body.trim().length > 0 && body.length <= limit;

  return (
    <div className="border-t border-slate-200 bg-white p-3">
      <div className="mb-2 flex items-center gap-1" role="tablist">
        {(["public", "internal"] as const).map((m) => (
          <button key={m} role="tab" aria-selected={mode === m} onClick={() => setMode(m)}
            className={clsx("flex items-center gap-1 rounded px-2.5 py-1 text-sm", mode === m ? (m === "internal" ? "bg-amber-100 text-amber-900" : "bg-brand-50 text-brand-700") : "text-slate-600 hover:bg-slate-100")}>
            {m === "public" ? <Send className="size-3.5" aria-hidden /> : <StickyNote className="size-3.5" aria-hidden />}
            {m === "public" ? "Reply" : "Internal note"}
          </button>
        ))}
        {conv && mode === "public" && (
          <span className="ml-auto flex items-center gap-1 text-xs text-slate-500">
            <ChannelIcon channel={conv.channel} className="size-3.5" /> Replying by {channelName(conv.channel)}
            {conv.channel === "whatsapp" && (conv.window_open ? ` · window open until ${dateTime(conv.window_expires_at)}` : " · 24-hour window closed")}
          </span>
        )}
      </div>
      {needsTemplate ? (
        <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm">
          <p className="flex items-center gap-1 font-medium text-amber-900"><AlertTriangle className="size-4" aria-hidden /> Template required. The student last wrote more than 24 hours ago, so WhatsApp only allows an approved template.</p>
          {templates.isLoading && <Spinner />}
          <select className={inputCls} value={template?.code ?? ""} onChange={(e) => { const t = templates.data?.items.find((x) => x.code === e.target.value) ?? null; setTemplate(t); setParams(t ? t.params.map((p) => (p === "ref" ? d.ref : "")) : []); }}>
            <option value="">Choose a template…</option>
            {templates.data?.items.map((t) => <option key={`${t.code}-${t.language}`} value={t.code}>{label(t.code)}</option>)}
          </select>
          {template && (
            <>
              {template.params.map((p, i) => (
                <Field key={p} label={label(p)}><input className={inputCls} value={params[i] ?? ""} onChange={(e) => setParams((ps) => ps.map((x, j) => (j === i ? e.target.value : x)))} /></Field>
              ))}
              <p className="rounded bg-white p-2 text-slate-700">{template.body.replace(/\{\{\s*(\w+)\s*\}\}/g, (_, k) => params[template.params.indexOf(k)] || `{${k}}`)}</p>
            </>
          )}
        </div>
      ) : (
        <>
          <textarea
            className={clsx(inputCls, "min-h-24 resize-y", mode === "internal" && "bg-amber-50")}
            placeholder={mode === "public" ? "Write a reply to the student…" : "Write a note for colleagues. Students never see notes."}
            value={body} onChange={(e) => { setBody(e.target.value); if (mode === "public") touchLock(); }}
            aria-label={mode === "public" ? "Reply" : "Internal note"}
          />
          <div className={clsx("text-right text-xs", body.length > limit ? "text-red-700" : "text-slate-500")}>{body.length} / {limit}</div>
        </>
      )}
      {confirmLock && (
        <div className="mt-2 flex items-center gap-2 rounded border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900" role="alert">
          <Lock className="size-4" aria-hidden /> {lockedBy?.name || "Another agent"} is replying right now. Send anyway?
          <Button size="sm" variant="secondary" onClick={() => send.mutate(true)}>Send anyway</Button>
        </div>
      )}
      {send.error && !confirmLock && (
        <p className="mt-2 text-sm text-red-700" role="alert">
          {(send.error as ApiError).code === "TEMPLATE_REQUIRED" ? "The WhatsApp window has closed. Choose a template." : `Not sent: ${(send.error as Error).message}`}{" "}
          <button className="underline" onClick={() => send.mutate(false)}>Retry</button>
        </p>
      )}
      <div className="mt-2 flex items-center gap-2">
        <label className="text-xs text-slate-600">
          Then set status{" "}
          <select className="rounded border border-slate-300 px-1 py-0.5 text-xs" value={after} onChange={(e) => setAfter(e.target.value)}>
            <option value="">(no change)</option>
            <option value="pending_student">Waiting for student</option>
            <option value="pending_internal">Waiting internally</option>
          </select>
        </label>
        <CannedPicker ticketId={d.id} onPick={(text) => { setMode("public"); setBody((b) => (b ? `${b}\n\n${text}` : text)); }} />
        <span className="sr-only">{codes.length}</span>
        <Button className="ml-auto" disabled={!canSend || send.isPending} onClick={() => send.mutate(false)}>
          {mode === "internal" ? <StickyNote className="size-4" aria-hidden /> : <Send className="size-4" aria-hidden />}
          {send.isPending ? "Sending…" : mode === "internal" ? "Add note" : "Send"}
        </Button>
      </div>
    </div>
  );
}

function CannedPicker({ ticketId, onPick }: { ticketId: string; onPick: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  const canned = useQuery({ queryKey: ["canned"], queryFn: () => api<{ items: { id: string; title: string; body_md: string }[] }>("/canned-responses"), enabled: open });
  return (
    <div className="relative">
      <Button size="sm" variant="secondary" onClick={() => setOpen((o) => !o)} aria-expanded={open}>Canned reply <ChevronDown className="size-3" aria-hidden /></Button>
      {open && (
        <div className="absolute bottom-full left-0 z-10 mb-1 max-h-72 w-80 overflow-y-auto rounded-md border border-slate-200 bg-white p-1 shadow-lg">
          {canned.isLoading && <Spinner />}
          {canned.data?.items.map((c) => (
            <button key={c.id} className="block w-full rounded px-2 py-1.5 text-left hover:bg-slate-100"
              onClick={async () => { const r = await api<{ text: string }>(`/canned-responses/${c.id}/render`, { method: "POST", query: { ticket_id: ticketId } }); onPick(r.text); setOpen(false); }}>
              <div className="text-sm font-medium">{c.title}</div>
              <div className="line-clamp-2 text-xs text-slate-500">{c.body_md}</div>
            </button>
          ))}
          {canned.data?.items.length === 0 && <p className="p-2 text-sm text-slate-500">No canned replies yet.</p>}
        </div>
      )}
    </div>
  );
}

function Panel({ title, icon: Icon, children, defaultOpen }: { title: string; icon: typeof History; children: React.ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(!!defaultOpen);
  return (
    <div className="border-b border-slate-200">
      <button className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-sm font-semibold" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <Icon className="size-4 text-slate-500" aria-hidden />{title}
        {open ? <ChevronDown className="ml-auto size-4" aria-hidden /> : <ChevronRight className="ml-auto size-4" aria-hidden />}
      </button>
      {open && <div className="px-4 pb-4">{children}</div>}
    </div>
  );
}

type Context = {
  name: string; student_number: string; programme: string | null; campus: string | null; level: string | null; registration_status: string;
  funding_type: string | null; home_language: string; identities: { id: string; channel: string; status: string; number: string }[];
  recent_tickets: { id: string; ref: string; subject: string; status: string }[];
  cards: { fees: { balance?: string; due_amount?: string; due_date?: string; as_at?: string; unavailable?: boolean }; funding: { funder?: string; status_code?: string; outstanding_documents?: string[]; unavailable?: boolean } };
};

function StudentPanel({ d }: { d: TicketDetail }) {
  const [shown, setShown] = useState(false);
  const ctx = useQuery({ queryKey: ["context", d.student_id, d.id], queryFn: () => api<Context>(`/students/${d.student_id}/context`, { query: { ticket_id: d.id } }), enabled: shown && !!d.student_id });
  if (!d.student_id) return <p className="text-sm text-slate-600">This contact has not verified their identity, so no student record is linked. Ask them to link their number in the chat.</p>;
  if (!shown) {
    return (
      <div className="text-sm">
        <p className="mb-2 text-slate-600">Opening the student context records an access entry in the audit log.</p>
        <Button size="sm" variant="secondary" onClick={() => setShown(true)}><ShieldCheck className="size-4" aria-hidden /> Show student context</Button>
      </div>
    );
  }
  if (ctx.isLoading) return <Spinner />;
  if (ctx.error) {
    const e = ctx.error as ApiError;
    return <p className="text-sm text-red-700">{e.status === 403 ? "You need to be assigned to this ticket and signed in with multi-factor authentication to see the student context." : e.message}</p>;
  }
  const c = ctx.data!;
  return (
    <dl className="space-y-1.5 text-sm">
      <Row k="Name" v={c.name} /><Row k="Student number" v={c.student_number} /><Row k="Programme" v={`${c.programme ?? "-"} (${c.level ?? "-"})`} />
      <Row k="Campus" v={c.campus} /><Row k="Registration" v={label(c.registration_status)} /><Row k="Language" v={c.home_language === "zu" ? "isiZulu" : "English"} />
      <div className="rounded bg-white p-2 ring-1 ring-slate-200">
        <div className="text-xs font-semibold text-slate-500">Fees</div>
        {c.cards.fees.unavailable ? <p className="text-slate-500">Finance system not available</p> : <p>{money(c.cards.fees.balance ?? 0)} balance · {money(c.cards.fees.due_amount ?? 0)} due {c.cards.fees.due_date ?? ""}<br /><span className="text-xs text-slate-500">as at {dateTime(c.cards.fees.as_at)}</span></p>}
      </div>
      <div className="rounded bg-white p-2 ring-1 ring-slate-200">
        <div className="text-xs font-semibold text-slate-500">Funding</div>
        {c.cards.funding.unavailable ? <p className="text-slate-500">Funder status not available</p> : <p>{c.cards.funding.funder}: {label(c.cards.funding.status_code ?? "")}{c.cards.funding.outstanding_documents?.length ? ` · needs ${c.cards.funding.outstanding_documents.join(", ")}` : ""}</p>}
      </div>
      <div>
        <div className="text-xs font-semibold text-slate-500">Linked numbers</div>
        {c.identities.map((i) => <div key={i.id} className="flex items-center gap-1"><ChannelIcon channel={i.channel} className="size-3" />{i.number} <Badge tone={i.status === "verified" ? "green" : "amber"}>{label(i.status)}</Badge></div>)}
      </div>
      {c.recent_tickets.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-slate-500">Other requests</div>
          {c.recent_tickets.map((t) => <Link key={t.id} to={`/tickets/${t.id}`} className="block truncate text-brand-700 hover:underline">{t.ref} {t.subject} ({label(t.status)})</Link>)}
        </div>
      )}
    </dl>
  );
}

function Row({ k, v }: { k: string; v: string | null }) {
  return <div className="flex gap-2"><dt className="w-28 shrink-0 text-slate-500">{k}</dt><dd className="min-w-0">{v ?? "-"}</dd></div>;
}

function KnowledgePanel({ ticketId }: { ticketId: string }) {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const res = useQuery({ queryKey: ["kb", term], queryFn: () => api<{ items: { article_id: string; slug: string; title: string; snippet: string; score: number }[] }>("/knowledge/articles", { query: { q: term } }), enabled: term.length > 1 });
  return (
    <div className="text-sm">
      <form onSubmit={(e) => { e.preventDefault(); setTerm(q); }}><input className={inputCls} placeholder="Search approved articles" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search knowledge" /></form>
      {res.isLoading && <Spinner />}
      <ul className="mt-2 space-y-2">
        {res.data?.items.map((a) => (
          <li key={a.article_id} className="rounded bg-white p-2 ring-1 ring-slate-200">
            <div className="font-medium">{a.title}</div>
            <p className="line-clamp-3 text-xs text-slate-600">{a.snippet}</p>
            <button className="mt-1 text-xs text-brand-700 hover:underline" onClick={() => {
              const w = window as unknown as { __cite?: string[] };
              w.__cite = [...(w.__cite ?? []), a.article_id];
              window.dispatchEvent(new CustomEvent("desk:insert", { detail: `${a.snippet}\n(Source: ${a.title})` }));
            }}>Insert as reply and cite</button>
          </li>
        ))}
        {res.data?.items.length === 0 && <li className="text-slate-500">No approved article matches.</li>}
      </ul>
      <span className="sr-only">{ticketId}</span>
    </div>
  );
}

function HistoryPanel({ d }: { d: TicketDetail }) {
  return (
    <ol className="space-y-1.5 text-xs">
      {[...d.events].reverse().map((e, i) => (
        <li key={i} className="flex gap-2">
          <span className="w-24 shrink-0 text-slate-500">{relative(e.at)}</span>
          <span><span className="font-medium">{e.actor}</span> {label(e.event)}{e.after && Object.keys(e.after).length > 0 && <span className="text-slate-500"> {Object.entries(e.after).filter(([k]) => k !== "routing").map(([k, v]) => `${k}: ${String(v)}`).join(", ")}</span>}</span>
        </li>
      ))}
    </ol>
  );
}

function RelatedPanel({ d }: { d: TicketDetail }) {
  const qc = useQueryClient();
  const [ref, setRef] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function link(kind: "related" | "duplicate") {
    setErr(null);
    try {
      const found = await api<{ items: { id: string; ref: string }[] }>("/tickets", { query: { q: ref.trim() } });
      const other = found.items.find((t) => t.ref === ref.trim());
      if (!other) { setErr("No ticket with that reference in your queues."); return; }
      if (kind === "duplicate") await api(`/tickets/${d.id}/merge`, { method: "POST", body: { source_ids: [other.id] } });
      else await api(`/tickets/${d.id}/links`, { method: "POST", body: { other_ticket_id: other.id, kind } });
      setRef("");
      qc.invalidateQueries({ queryKey: ["ticket", d.id] });
    } catch (e) {
      setErr((e as Error).message);
    }
  }
  return (
    <div className="space-y-2 text-sm">
      {d.links.length === 0 && <p className="text-slate-500">No related tickets.</p>}
      {d.links.map((l) => <Link key={l.ticket_id} to={`/tickets/${l.ticket_id}`} className="block text-brand-700 hover:underline">{l.ref} ({l.kind})</Link>)}
      <input className={inputCls} placeholder="CC-2026-000123" value={ref} onChange={(e) => setRef(e.target.value)} aria-label="Ticket reference" />
      <div className="flex gap-2"><Button size="sm" variant="secondary" disabled={!ref} onClick={() => link("related")}>Link</Button><Button size="sm" variant="secondary" disabled={!ref} onClick={() => link("duplicate")}>Merge into this</Button></div>
      {err && <p className="text-xs text-red-700">{err}</p>}
    </div>
  );
}
