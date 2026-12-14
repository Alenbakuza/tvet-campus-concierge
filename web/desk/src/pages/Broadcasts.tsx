import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { AlertTriangle, Megaphone, Plus, Users } from "lucide-react";
import { useMemo, useState } from "react";
import { useMe } from "../components/Layout";
import { Badge, Button, Empty, ErrorNote, Field, Spinner, inputCls } from "../components/ui";
import { api } from "../lib/api";
import { dateTime, label } from "../lib/format";

type Broadcast = {
  id: string; title: string; status: string; purpose: string; emergency: boolean; topic: string; segment_id: string; channel_plan: string[];
  template_params: Record<string, string>; scheduled_at: string | null; created_by: string; approved_by: string | null; approved_by_2: string | null;
  review_comment: string | null; sent_count: number; failed_count: number; skipped_count: number; created_at: string;
};
type Stats = { recipients: number; processed: number; progress: number; sent: number; delivered: number; read: number; failed: number; opted_out: number; by_channel: Record<string, number> };
type Segment = { id: string; name: string; count: number | null; definition: Record<string, unknown> };
type Template = { code: string; params: string[] | null; body: string; category: string; approved: boolean };
type Options = { campuses: { id: string; name: string }[]; programmes: { id: string; name: string }[]; levels: string[]; study_years: number[]; funding_types: string[]; registration_statuses: string[]; languages: string[] };
type Preview = { count: number; sample: Record<string, unknown>[] };

const tone = (s: string) => (s === "sent" ? "green" : s === "sending" ? "blue" : s === "pending_approval" ? "amber" : s === "rejected" || s === "cancelled" ? "red" : s === "approved" || s === "scheduled" ? "violet" : "slate");
const TOPICS = ["general", "fees", "funding", "exams", "registration", "events"];

function MultiSelect({ legend, options, value, onChange }: { legend: string; options: { v: string; t: string }[]; value: string[]; onChange: (v: string[]) => void }) {
  if (!options.length) return null;
  return (
    <fieldset>
      <legend className="mb-1 text-xs font-medium text-slate-600">{legend}</legend>
      <div className="flex flex-wrap gap-1">
        {options.map((o) => {
          const on = value.includes(o.v);
          return <button type="button" key={o.v} aria-pressed={on} onClick={() => onChange(on ? value.filter((x) => x !== o.v) : [...value, o.v])}
            className={clsx("rounded px-2 py-1 text-xs ring-1", on ? "bg-brand-600 text-white ring-brand-600" : "bg-white ring-slate-300")}>{o.t}</button>;
        })}
      </div>
    </fieldset>
  );
}

/** Segment builder with live count and an anonymised sample (FR-CC-NT-02). */
function SegmentBuilder({ onSaved }: { onSaved: (id: string) => void }) {
  const opts = useQuery({ queryKey: ["segment-options"], queryFn: () => api<Options>("/segments/options") });
  const [name, setName] = useState("");
  const [def, setDef] = useState<Record<string, string[]>>({});
  const definition = useMemo(() => {
    const d: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(def)) if (v.length) d[k] = k === "study_years" ? v.map(Number) : v;
    return Object.keys(d).length ? d : { all: true };
  }, [def]);
  const preview = useQuery({ queryKey: ["segment-preview", definition], queryFn: () => api<Preview>("/segments/preview", { method: "POST", body: { definition } }) });
  const save = useMutation({ mutationFn: () => api<Segment>("/segments", { method: "POST", body: { name, definition } }), onSuccess: (s) => onSaved(s.id) });
  const set = (k: string) => (v: string[]) => setDef((d) => ({ ...d, [k]: v }));
  if (opts.isPending) return <Spinner />;
  if (opts.error) return <ErrorNote error={opts.error} />;
  const o = opts.data!;
  return (
    <div className="space-y-3 rounded-lg bg-slate-50 p-3">
      <MultiSelect legend="Campus" options={o.campuses.map((c) => ({ v: c.id, t: c.name }))} value={def.campus_ids ?? []} onChange={set("campus_ids")} />
      <MultiSelect legend="Programme" options={o.programmes.map((c) => ({ v: c.id, t: c.name }))} value={def.programme_ids ?? []} onChange={set("programme_ids")} />
      <MultiSelect legend="Level" options={o.levels.map((x) => ({ v: x, t: x }))} value={def.levels ?? []} onChange={set("levels")} />
      <MultiSelect legend="Year of study" options={o.study_years.map((x) => ({ v: String(x), t: String(x) }))} value={def.study_years ?? []} onChange={set("study_years")} />
      <MultiSelect legend="Funding" options={o.funding_types.map((x) => ({ v: x, t: label(x) }))} value={def.funding_types ?? []} onChange={set("funding_types")} />
      <MultiSelect legend="Registration" options={o.registration_statuses.map((x) => ({ v: x, t: label(x) }))} value={def.registration_statuses ?? []} onChange={set("registration_statuses")} />
      <MultiSelect legend="Language" options={o.languages.map((x) => ({ v: x, t: x === "zu" ? "isiZulu" : "English" }))} value={def.languages ?? []} onChange={set("languages")} />
      <div className="rounded-md bg-white p-2 text-sm ring-1 ring-slate-200">
        <div className="flex items-center gap-1.5 font-medium"><Users className="size-4" aria-hidden />{preview.data ? `${preview.data.count} students` : "Counting…"}</div>
        {preview.data && preview.data.sample.length > 0 && (
          <ul className="mt-1 space-y-0.5 text-xs text-slate-500">
            {preview.data.sample.map((r, i) => <li key={i}>{[r.campus, r.programme, r.level, r.funding_type, r.registration].filter(Boolean).map(String).join(" · ")}</li>)}
          </ul>
        )}
        <p className="mt-1 text-xs text-slate-400">The sample has no names, numbers or contact details.</p>
      </div>
      <div className="flex gap-2">
        <input className={inputCls} placeholder="Segment name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Segment name" />
        <Button variant="secondary" disabled={name.trim().length < 3 || save.isPending} onClick={() => save.mutate()}>Save segment</Button>
      </div>
      {save.error && <ErrorNote error={save.error} />}
    </div>
  );
}

function Compose({ emergencyOnly, onDone }: { emergencyOnly: boolean; onDone: () => void }) {
  const qc = useQueryClient();
  const segs = useQuery({ queryKey: ["segments"], queryFn: () => api<{ items: Segment[] }>("/segments") });
  const tpls = useQuery({ queryKey: ["broadcast-templates"], queryFn: () => api<{ items: Template[] }>("/broadcast-templates") });
  const [building, setBuilding] = useState(false);
  const [f, setF] = useState({
    title: "", segment_id: "", template_code: emergencyOnly ? "emergency_notice" : "notice_general", topic: "general",
    purpose: emergencyOnly ? "emergency" : "service", channel_plan: ["whatsapp", "sms", "app"], scheduled_at: "",
  });
  const [params, setParams] = useState<Record<string, string>>({});
  const tpl = tpls.data?.items.find((t) => t.code === f.template_code);
  const create = useMutation({
    mutationFn: () => api<Broadcast>("/broadcasts", {
      method: "POST",
      body: { ...f, template_params: params, scheduled_at: f.scheduled_at ? new Date(f.scheduled_at).toISOString() : null },
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["broadcasts"] }); onDone(); },
  });
  const ready = f.title.trim().length >= 3 && f.segment_id && (tpl?.params ?? []).every((p) => params[p]?.trim());
  return (
    <div className="space-y-3 rounded-lg bg-white p-4 ring-1 ring-slate-200">
      <h2 className="font-semibold">{emergencyOnly || f.purpose === "emergency" ? "New emergency broadcast" : "New broadcast"}</h2>
      {f.purpose === "emergency" && <p className="flex gap-1.5 rounded bg-red-50 p-2 text-xs text-red-900"><AlertTriangle className="size-4 shrink-0" aria-hidden />Emergencies need two approvers who did not create them, and are sent during quiet hours and to muted topics.</p>}
      <Field label="Title (staff only)"><input className={inputCls} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
      <Field label="Audience">
        <div className="flex gap-2">
          <select className={inputCls} value={f.segment_id} onChange={(e) => setF({ ...f, segment_id: e.target.value })}>
            <option value="">Choose a segment</option>
            {segs.data?.items.map((s) => <option key={s.id} value={s.id}>{s.name}{s.count != null ? ` (${s.count})` : ""}</option>)}
          </select>
          <Button variant="ghost" size="sm" onClick={() => setBuilding((b) => !b)}>{building ? "Close" : "New segment"}</Button>
        </div>
      </Field>
      {building && <SegmentBuilder onSaved={(id) => { qc.invalidateQueries({ queryKey: ["segments"] }); setF((x) => ({ ...x, segment_id: id })); setBuilding(false); }} />}
      <div className="grid grid-cols-2 gap-3">
        {!emergencyOnly && (
          <Field label="Purpose">
            <select className={inputCls} value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })}>
              <option value="service">Service</option><option value="marketing">College news (needs marketing consent)</option>
            </select>
          </Field>
        )}
        <Field label="Topic"><select className={inputCls} value={f.topic} onChange={(e) => setF({ ...f, topic: e.target.value })}>{TOPICS.map((t) => <option key={t} value={t}>{label(t)}</option>)}</select></Field>
      </div>
      <Field label="Approved message template" hint="WhatsApp only allows approved templates outside the 24-hour window.">
        <select className={inputCls} value={f.template_code} onChange={(e) => { setF({ ...f, template_code: e.target.value }); setParams({}); }}>
          {tpls.data?.items.filter((t) => t.approved).map((t) => <option key={t.code} value={t.code}>{label(t.code)}</option>)}
        </select>
      </Field>
      {tpl && <p className="whitespace-pre-line rounded bg-slate-50 p-2 text-xs text-slate-600">{tpl.body}</p>}
      {(tpl?.params ?? []).map((p) => (
        <Field key={p} label={label(p)}>
          {p === "body" ? <textarea className={`${inputCls} min-h-20`} value={params[p] ?? ""} onChange={(e) => setParams({ ...params, [p]: e.target.value })} />
            : <input className={inputCls} value={params[p] ?? ""} onChange={(e) => setParams({ ...params, [p]: e.target.value })} />}
        </Field>
      ))}
      <fieldset>
        <legend className="mb-1 text-sm font-medium">Channels, in order of preference</legend>
        <div className="flex gap-3 text-sm">
          {["whatsapp", "sms", "app"].map((c) => (
            <label key={c} className="flex items-center gap-1"><input type="checkbox" checked={f.channel_plan.includes(c)}
              onChange={(e) => setF({ ...f, channel_plan: e.target.checked ? [...f.channel_plan, c] : f.channel_plan.filter((x) => x !== c) })} />{c === "app" ? "App notice" : c === "sms" ? "SMS" : "WhatsApp"}</label>
          ))}
        </div>
      </fieldset>
      <Field label="Send at (leave empty to send once approved)"><input type="datetime-local" className={inputCls} value={f.scheduled_at} onChange={(e) => setF({ ...f, scheduled_at: e.target.value })} /></Field>
      {create.error && <ErrorNote error={create.error} />}
      <div className="flex gap-2">
        <Button disabled={!ready || !f.channel_plan.length || create.isPending} onClick={() => create.mutate()}>Save draft</Button>
        <Button variant="ghost" onClick={onDone}>Cancel</Button>
      </div>
    </div>
  );
}

function Detail({ b, meId }: { b: Broadcast; meId: string | undefined }) {
  const qc = useQueryClient();
  const [comment, setComment] = useState("");
  const live = ["sending", "sent"].includes(b.status);
  const stats = useQuery({ queryKey: ["broadcast-stats", b.id], queryFn: () => api<Stats>(`/broadcasts/${b.id}/stats`), enabled: live, refetchInterval: b.status === "sending" ? 3000 : false });
  const act = useMutation({
    mutationFn: (a: "submit" | "approve" | "reject" | "cancel") => api(`/broadcasts/${b.id}/${a}`, { method: "POST", body: a === "reject" ? { comment } : undefined }),
    onSuccess: () => { setComment(""); qc.invalidateQueries({ queryKey: ["broadcasts"] }); },
  });
  const mine = b.created_by === meId;
  const approvedOnce = b.emergency && b.approved_by && !b.approved_by_2;
  const iApproved = b.approved_by === meId;
  const s = stats.data;
  return (
    <div className="space-y-3 text-sm">
      <div className="flex items-center gap-2">
        <h2 className="flex-1 text-lg font-semibold">{b.title}</h2>
        {b.emergency && <Badge tone="red"><AlertTriangle className="size-3" aria-hidden />Emergency</Badge>}
        <Badge tone={tone(b.status)}>{label(b.status)}</Badge>
      </div>
      <p className="text-slate-600">{label(b.purpose)} · topic {label(b.topic)} · {b.channel_plan.join(", ")} · created {dateTime(b.created_at)}{b.scheduled_at && ` · scheduled ${dateTime(b.scheduled_at)}`}</p>
      {Object.entries(b.template_params).map(([k, v]) => <p key={k} className="whitespace-pre-line rounded bg-slate-50 p-2"><span className="text-xs text-slate-500">{label(k)}</span><br />{v}</p>)}
      {b.review_comment && <p className="rounded bg-amber-50 p-2 text-amber-900">Reviewer: {b.review_comment}</p>}
      {approvedOnce && <p className="rounded bg-amber-50 p-2 text-amber-900">One approval recorded. A second, different approver is needed.</p>}
      {s && (
        <div className="space-y-2">
          <div className="h-2 overflow-hidden rounded bg-slate-200"><div className="h-full bg-brand-600 transition-all" style={{ width: `${Math.round(s.progress * 100)}%` }} /></div>
          <div className="grid grid-cols-3 gap-2 text-center">
            {[["Recipients", s.recipients], ["Sent", s.sent], ["Delivered", s.delivered], ["Read", s.read], ["Failed", s.failed], ["No consent", s.opted_out]].map(([k, v]) => (
              <div key={k as string} className="rounded bg-slate-50 p-2"><div className="text-lg font-semibold tabular-nums">{v}</div><div className="text-xs text-slate-500">{k}</div></div>
            ))}
          </div>
          {Object.keys(s.by_channel).length > 0 && <p className="text-xs text-slate-500">By channel: {Object.entries(s.by_channel).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>}
        </div>
      )}
      {act.error && <ErrorNote error={act.error} />}
      <div className="flex flex-wrap gap-2">
        {b.status === "draft" && <Button onClick={() => act.mutate("submit")} disabled={act.isPending}>Submit for approval</Button>}
        {b.status === "pending_approval" && !mine && !iApproved && (
          <>
            <Button onClick={() => act.mutate("approve")} disabled={act.isPending}>Approve</Button>
            <input className={`${inputCls} !w-48`} placeholder="Reason to reject" value={comment} onChange={(e) => setComment(e.target.value)} aria-label="Reason to reject" />
            <Button variant="danger" onClick={() => act.mutate("reject")} disabled={comment.trim().length < 3 || act.isPending}>Reject</Button>
          </>
        )}
        {b.status === "pending_approval" && mine && <p className="text-slate-500">Waiting for another officer to approve. You cannot approve your own broadcast.</p>}
        {["draft", "pending_approval", "approved", "scheduled", "sending"].includes(b.status) && (
          <Button variant="ghost" onClick={() => { if (window.confirm("Cancel this broadcast?")) act.mutate("cancel"); }} disabled={act.isPending}>Cancel broadcast</Button>
        )}
      </div>
    </div>
  );
}

/** Broadcasts (FR-CC-NT-01..05): compose to a segment, four-eyes approval, throttled sending and delivery stats. */
export function BroadcastsPage() {
  const me = useMe();
  const roles = me.data?.roles ?? [];
  const isComms = roles.includes("communications_officer");
  const isSup = roles.includes("supervisor");
  const [composing, setComposing] = useState<null | "normal" | "emergency">(null);
  const [selected, setSelected] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["broadcasts"], queryFn: () => api<{ items: Broadcast[] }>("/broadcasts"), refetchInterval: 10_000 });
  const b = q.data?.items.find((x) => x.id === selected);
  return (
    <div className="grid h-full min-h-0 lg:grid-cols-[minmax(0,1fr)_30rem]">
      <section className="scroll-thin min-h-0 overflow-y-auto p-6">
        <div className="mb-3 flex items-center gap-2">
          <h1 className="flex-1 text-xl font-semibold">Broadcasts</h1>
          {isComms && <Button onClick={() => { setComposing("normal"); setSelected(null); }}><Plus className="size-4" aria-hidden />New broadcast</Button>}
          {isSup && <Button variant="danger" onClick={() => { setComposing("emergency"); setSelected(null); }}><AlertTriangle className="size-4" aria-hidden />Emergency</Button>}
        </div>
        {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : q.data!.items.length === 0 ? <Empty title="No broadcasts yet" /> : (
          <ul className="divide-y divide-slate-100 overflow-hidden rounded-lg bg-white ring-1 ring-slate-200">
            {q.data!.items.map((x) => (
              <li key={x.id}>
                <button onClick={() => { setSelected(x.id); setComposing(null); }} className={clsx("flex w-full items-center gap-3 px-4 py-3 text-left text-sm hover:bg-slate-50", selected === x.id && "bg-brand-50")}>
                  {x.emergency ? <AlertTriangle className="size-4 text-red-600" aria-label="Emergency" /> : <Megaphone className="size-4 text-slate-400" aria-hidden />}
                  <span className="min-w-0 flex-1"><span className="font-medium">{x.title}</span><span className="block text-xs text-slate-500">{label(x.topic)} · {dateTime(x.created_at)}</span></span>
                  {x.status === "sent" && <span className="text-xs text-slate-500 tabular-nums">{x.sent_count} sent</span>}
                  <Badge tone={tone(x.status)}>{label(x.status)}</Badge>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <aside className="scroll-thin min-h-0 overflow-y-auto border-l border-slate-200 bg-slate-50 p-5">
        {composing ? <Compose emergencyOnly={composing === "emergency"} onDone={() => setComposing(null)} />
          : b ? <Detail b={b} meId={me.data?.id} /> : <Empty title="Choose a broadcast or start a new one" />}
      </aside>
    </div>
  );
}
