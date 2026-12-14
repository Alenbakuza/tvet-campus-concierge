import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { useMe } from "../components/Layout";
import { Badge, Button, Empty, ErrorNote, Field, Spinner, inputCls } from "../components/ui";
import { api } from "../lib/api";
import { dateTime, label } from "../lib/format";

type SurveyRow = { id: string; title: string; kind: string; status: string; identified: boolean };
type Group = { group: string | null; responses?: number; average?: number; low?: number; suppressed_groups?: number; note?: string };
type QResult = { question: string; kind: string; groups?: Group[]; counts?: Record<string, number>; responses?: number };
type Results = { survey_id?: string; responses?: number; questions?: QResult[] } & Record<string, unknown>;
type Followup = { id: string; kind: string; ticket_id: string | null; note: string | null; status: string; created_at: string };
type Q = { kind: "scale" | "single" | "multi" | "text"; prompt: string; required: boolean; choices: string };

function ResultsView({ id }: { id: string }) {
  const [by, setBy] = useState("all");
  const q = useQuery({ queryKey: ["survey-results", id, by], queryFn: () => api<Results>(`/surveys/${id}/results`, { query: { by } }) });
  const questions = (q.data?.questions ?? []) as QResult[];
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-sm">
        <span className="text-slate-600">Group by</span>
        <select className={`${inputCls} !w-44`} value={by} onChange={(e) => setBy(e.target.value)} aria-label="Group by">
          {["all", "campus_id", "category", "agent_id", "case_kind"].map((x) => <option key={x} value={x}>{x === "all" ? "Everyone" : label(x.replace("_id", ""))}</option>)}
        </select>
      </div>
      {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} /> : questions.length === 0 ? <Empty title="No responses yet" /> : questions.map((r, i) => (
        <div key={i} className="rounded-lg bg-white p-3 text-sm ring-1 ring-slate-200">
          <div className="mb-2 font-medium">{r.question}</div>
          {r.groups && (
            <table className="w-full text-left">
              <thead className="text-xs text-slate-500"><tr><th>Group</th><th>Responses</th><th>Average</th><th>Rated 1 or 2</th></tr></thead>
              <tbody>
                {r.groups.map((g, j) => g.group === null ? (
                  <tr key={j}><td colSpan={4} className="pt-1 text-xs text-slate-500">{g.note}{g.suppressed_groups ? ` (${g.suppressed_groups} hidden)` : ""}</td></tr>
                ) : (
                  <tr key={j}><td>{g.group === "all" ? "Everyone" : g.group}</td><td className="tabular-nums">{g.responses}</td><td className="font-semibold tabular-nums">{g.average}</td><td className="tabular-nums">{g.low}</td></tr>
                ))}
              </tbody>
            </table>
          )}
          {r.counts && (Object.keys(r.counts).length ? (
            <ul className="space-y-1">
              {Object.entries(r.counts).map(([k, v]) => (
                <li key={k} className="flex items-center gap-2"><span className="w-40 truncate">{k}</span><span className="h-2 rounded bg-brand-500" style={{ width: `${Math.max(4, (v / (r.responses || 1)) * 200)}px` }} /><span className="tabular-nums">{v}</span></li>
              ))}
            </ul>
          ) : <p className="text-xs text-slate-500">Hidden until there are enough responses to keep answers anonymous.</p>)}
          {r.kind === "text" && <p className="text-xs text-slate-500">{r.responses} written answers. Free text is not shown here, to protect anonymity.</p>}
        </div>
      ))}
    </div>
  );
}

function NewSurvey({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const segs = useQuery({ queryKey: ["segments"], queryFn: () => api<{ items: { id: string; name: string }[] }>("/segments"), retry: false });
  const [title, setTitle] = useState("");
  const [identified, setIdentified] = useState(false);
  const [segment, setSegment] = useState("");
  const [qs, setQs] = useState<Q[]>([{ kind: "scale", prompt: "", required: true, choices: "" }]);
  const create = useMutation({
    mutationFn: () => api("/surveys", {
      method: "POST",
      body: {
        title, identified, segment_id: segment || null,
        questions: qs.map((q) => ({
          kind: q.kind, prompt: q.prompt, required: q.required,
          options: q.kind === "scale" ? { min: 1, max: 5 } : q.kind === "text" ? null : { choices: q.choices.split("\n").map((c) => c.trim()).filter(Boolean) },
        })),
      },
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["surveys"] }); onDone(); },
  });
  const upd = (i: number, p: Partial<Q>) => setQs((l) => l.map((q, j) => (j === i ? { ...q, ...p } : q)));
  const valid = title.trim().length >= 3 && qs.every((q) => q.prompt.trim().length >= 3 && (q.kind === "scale" || q.kind === "text" || q.choices.split("\n").filter((c) => c.trim()).length >= 2));
  return (
    <div className="space-y-3 rounded-lg bg-white p-4 text-sm ring-1 ring-slate-200">
      <h2 className="font-semibold">New survey</h2>
      <Field label="Title (shown to students)"><input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="Who is asked">
        <select className={inputCls} value={segment} onChange={(e) => setSegment(e.target.value)}>
          <option value="">All students</option>
          {segs.data?.items.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
      </Field>
      <label className="flex items-center gap-2"><input type="checkbox" checked={identified} onChange={(e) => setIdentified(e.target.checked)} /> Link answers to the student (otherwise anonymous; students are told which)</label>
      {qs.map((q, i) => (
        <div key={i} className="space-y-2 rounded bg-slate-50 p-2">
          <div className="flex gap-2">
            <select className={`${inputCls} !w-36`} value={q.kind} onChange={(e) => upd(i, { kind: e.target.value as Q["kind"] })} aria-label={`Question ${i + 1} type`}>
              <option value="scale">Rating 1–5</option><option value="single">One choice</option><option value="multi">Several choices</option><option value="text">Written answer</option>
            </select>
            <input className={inputCls} placeholder={`Question ${i + 1}`} value={q.prompt} onChange={(e) => upd(i, { prompt: e.target.value })} aria-label={`Question ${i + 1}`} />
            {qs.length > 1 && <Button variant="ghost" size="sm" onClick={() => setQs((l) => l.filter((_, j) => j !== i))} aria-label="Remove question"><Trash2 className="size-4" aria-hidden /></Button>}
          </div>
          {(q.kind === "single" || q.kind === "multi") && <textarea className={`${inputCls} min-h-16`} placeholder="One choice per line" value={q.choices} onChange={(e) => upd(i, { choices: e.target.value })} aria-label="Choices" />}
          <label className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={q.required} onChange={(e) => upd(i, { required: e.target.checked })} />Required</label>
        </div>
      ))}
      {qs.length < 10 && <Button variant="ghost" size="sm" onClick={() => setQs((l) => [...l, { kind: "scale", prompt: "", required: true, choices: "" }])}><Plus className="size-4" aria-hidden />Add question</Button>}
      {create.error && <ErrorNote error={create.error} />}
      <div className="flex gap-2"><Button disabled={!valid || create.isPending} onClick={() => create.mutate()}>Open survey</Button><Button variant="ghost" onClick={onDone}>Cancel</Button></div>
    </div>
  );
}

/** Surveys and follow-ups (FR-CC-SV-01..04): results with small groups hidden, ad hoc surveys, low-rating follow-ups. */
export function SurveysPage() {
  const qc = useQueryClient();
  const me = useMe();
  const isSup = me.data?.roles.includes("supervisor") ?? false;
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const list = useQuery({ queryKey: ["surveys"], queryFn: () => api<{ items: SurveyRow[] }>("/surveys") });
  const follow = useQuery({ queryKey: ["followups"], queryFn: () => api<{ items: Followup[] }>("/followups"), enabled: isSup });
  const status = useMutation({
    mutationFn: ({ id, s }: { id: string; s: "open" | "closed" }) => api(`/surveys/${id}/status`, { method: "POST", body: { status: s } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["surveys"] }),
  });
  const sel = list.data?.items.find((x) => x.id === selected);
  return (
    <div className="grid h-full min-h-0 lg:grid-cols-[22rem_minmax(0,1fr)]">
      <section className="scroll-thin min-h-0 space-y-4 overflow-y-auto border-r border-slate-200 bg-white p-4">
        <div className="flex items-center"><h1 className="flex-1 text-xl font-semibold">Surveys</h1><Button size="sm" onClick={() => { setCreating(true); setSelected(null); }}><Plus className="size-4" aria-hidden />New</Button></div>
        {list.isPending ? <Spinner /> : list.error ? <ErrorNote error={list.error} /> : (
          <ul className="space-y-1">
            {list.data!.items.map((s) => (
              <li key={s.id}>
                <button onClick={() => { setSelected(s.id); setCreating(false); }} className={clsx("w-full rounded px-2 py-2 text-left text-sm hover:bg-slate-50", selected === s.id && "bg-brand-50")}>
                  <div className="font-medium">{s.title}</div>
                  <div className="flex gap-1 pt-0.5"><Badge>{s.kind === "adhoc" ? "Ad hoc" : label(s.kind)}</Badge><Badge tone={s.status === "open" ? "green" : "slate"}>{label(s.status)}</Badge>{!s.identified && <Badge tone="violet">Anonymous</Badge>}</div>
                </button>
              </li>
            ))}
          </ul>
        )}
        {isSup && (
          <div>
            <h2 className="mb-1 font-semibold">Follow-ups</h2>
            {follow.isPending ? <Spinner /> : follow.error ? <ErrorNote error={follow.error} /> : follow.data!.items.length === 0 ? <p className="text-sm text-slate-500">None open.</p> : (
              <ul className="space-y-2 text-sm">
                {follow.data!.items.map((f) => (
                  <li key={f.id} className="rounded bg-amber-50 p-2">
                    <div className="font-medium">{label(f.kind)}</div>
                    {f.note && <p className="text-xs text-slate-700">{f.note}</p>}
                    <div className="text-xs text-slate-500">{dateTime(f.created_at)}{f.ticket_id && <> · <Link className="underline" to={`/tickets/${f.ticket_id}`}>Open ticket</Link></>}</div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>
      <section className="scroll-thin min-h-0 overflow-y-auto p-6">
        {creating ? <NewSurvey onDone={() => setCreating(false)} /> : sel ? (
          <div className="space-y-4">
            <div className="flex items-center gap-2">
              <h2 className="flex-1 text-lg font-semibold">{sel.title}</h2>
              {sel.kind === "adhoc" && (sel.status === "open"
                ? <Button variant="secondary" size="sm" onClick={() => status.mutate({ id: sel.id, s: "closed" })}>Close survey</Button>
                : <Button variant="secondary" size="sm" onClick={() => status.mutate({ id: sel.id, s: "open" })}>Reopen</Button>)}
            </div>
            <ResultsView id={sel.id} />
          </div>
        ) : <Empty title="Choose a survey to see results" />}
      </section>
    </div>
  );
}
