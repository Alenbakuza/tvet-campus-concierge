import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { CheckCircle2, Play, Plus, XCircle } from "lucide-react";
import { useState } from "react";
import { Badge, Button, ErrorNote, Field, Spinner, inputCls } from "../components/ui";
import { api } from "../lib/api";
import { label } from "../lib/format";

type Rule = { id: string; priority_order: number; conditions: Record<string, unknown>; queue_id: string; active: boolean };
type Queues = { items: { id: string; name: string }[]; categories: string[] };
type Trace = { queue_id: string | null; queue: string | null; rule_id: string | null; steps: { rule_id: string; matched: boolean; why: string }[] };

/** A-05: routing rules with a simulator. New rules start inactive and can be tried before switching them on. */
export function Routing() {
  const qc = useQueryClient();
  const rules = useQuery({ queryKey: ["routing-rules"], queryFn: () => api<{ items: Rule[] }>("/admin/routing-rules") });
  const queues = useQuery({ queryKey: ["queues", "config"], queryFn: () => api<Queues>("/queues") });
  const qname = (id: string | null) => queues.data?.items.find((q) => q.id === id)?.name ?? "-";

  const [sim, setSim] = useState({ category: "fees", priority: "normal", language: "", welfare: false, include: "" });
  const simulate = useMutation({
    mutationFn: () => api<Trace>("/admin/routing-rules/simulate", { method: "POST", body: {
      category: sim.category, priority: sim.priority, language: sim.language || null, welfare: sim.welfare,
      include_inactive_rule_id: sim.include || null } }),
  });

  const [draft, setDraft] = useState({ order: 500, category: "", priority: "", language: "", welfare: false, queue_id: "" });
  const create = useMutation({
    mutationFn: () => {
      const conditions: Record<string, unknown> = {};
      if (draft.category) conditions.category = draft.category;
      if (draft.priority) conditions.priority = draft.priority;
      if (draft.language) conditions.language = draft.language;
      if (draft.welfare) conditions.welfare = true;
      return api("/admin/routing-rules", { method: "POST", body: { priority_order: draft.order, conditions, queue_id: draft.queue_id } });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["routing-rules"] }),
  });

  if (rules.isLoading || queues.isLoading) return <Spinner label="Loading rules" />;
  if (rules.error) return <div className="p-6"><ErrorNote error={rules.error} /></div>;
  const cats = queues.data?.categories ?? [];

  return (
    <div className="scroll-thin grid h-full gap-6 overflow-y-auto p-6 xl:grid-cols-[minmax(0,1fr)_26rem]">
      <section>
        <h1 className="mb-3 text-xl font-semibold">Routing rules</h1>
        <p className="mb-3 text-sm text-slate-600">Rules are checked in order. The first active rule whose conditions all match picks the queue. A ticket no rule matches goes to the default queue.</p>
        <div className="overflow-x-auto rounded-lg bg-white ring-1 ring-slate-200">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500"><tr><th className="p-2">Order</th><th className="p-2">When</th><th className="p-2">Queue</th><th className="p-2">State</th></tr></thead>
            <tbody>
              {rules.data!.items.map((r) => (
                <tr key={r.id} className={clsx("border-t border-slate-100", simulate.data?.rule_id === r.id && "bg-emerald-50")}>
                  <td className="p-2 tabular-nums">{r.priority_order}</td>
                  <td className="p-2">{Object.keys(r.conditions).length === 0 ? <span className="text-slate-500">Anything</span> :
                    Object.entries(r.conditions).map(([k, v]) => <Badge key={k} className="mr-1">{label(k)} = {Array.isArray(v) ? v.join(" or ") : String(v)}</Badge>)}</td>
                  <td className="p-2">{qname(r.queue_id)}</td>
                  <td className="p-2">{r.active ? <Badge tone="green">Active</Badge> : <Badge>Inactive</Badge>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <h2 className="mt-6 mb-2 font-semibold">Add a rule</h2>
        <div className="grid grid-cols-2 gap-3 rounded-lg bg-white p-4 ring-1 ring-slate-200 md:grid-cols-3">
          <Field label="Order"><input type="number" className={inputCls} value={draft.order} onChange={(e) => setDraft({ ...draft, order: Number(e.target.value) })} /></Field>
          <Field label="Category"><select className={inputCls} value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value })}><option value="">Any</option>{cats.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
          <Field label="Priority"><select className={inputCls} value={draft.priority} onChange={(e) => setDraft({ ...draft, priority: e.target.value })}><option value="">Any</option>{["low", "normal", "high", "urgent"].map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
          <Field label="Language"><select className={inputCls} value={draft.language} onChange={(e) => setDraft({ ...draft, language: e.target.value })}><option value="">Any</option><option value="en">English</option><option value="zu">isiZulu</option></select></Field>
          <Field label="Queue"><select className={inputCls} value={draft.queue_id} onChange={(e) => setDraft({ ...draft, queue_id: e.target.value })}><option value="">Choose…</option>{queues.data?.items.map((q) => <option key={q.id} value={q.id}>{q.name}</option>)}</select></Field>
          <label className="flex items-end gap-2 pb-2 text-sm"><input type="checkbox" checked={draft.welfare} onChange={(e) => setDraft({ ...draft, welfare: e.target.checked })} /> Welfare only</label>
          <div className="col-span-full flex items-center gap-3">
            <Button disabled={!draft.queue_id || create.isPending} onClick={() => create.mutate()}><Plus className="size-4" aria-hidden /> Add as inactive</Button>
            <span className="text-xs text-slate-500">Try it in the simulator before an administrator switches it on.</span>
          </div>
          {create.error && <p className="col-span-full text-sm text-red-700">{(create.error as Error).message}</p>}
        </div>
      </section>

      <section>
        <h2 className="mb-3 text-xl font-semibold">Simulator</h2>
        <div className="space-y-3 rounded-lg bg-white p-4 ring-1 ring-slate-200">
          <Field label="Category"><select className={inputCls} value={sim.category} onChange={(e) => setSim({ ...sim, category: e.target.value })}>{cats.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
          <Field label="Priority"><select className={inputCls} value={sim.priority} onChange={(e) => setSim({ ...sim, priority: e.target.value })}>{["low", "normal", "high", "urgent"].map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
          <Field label="Language"><select className={inputCls} value={sim.language} onChange={(e) => setSim({ ...sim, language: e.target.value })}><option value="">Not known</option><option value="en">English</option><option value="zu">isiZulu</option></select></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={sim.welfare} onChange={(e) => setSim({ ...sim, welfare: e.target.checked })} /> Welfare concern</label>
          <Field label="Also try an inactive rule"><select className={inputCls} value={sim.include} onChange={(e) => setSim({ ...sim, include: e.target.value })}><option value="">None</option>{rules.data!.items.filter((r) => !r.active).map((r) => <option key={r.id} value={r.id}>Order {r.priority_order} to {qname(r.queue_id)}</option>)}</select></Field>
          <Button onClick={() => simulate.mutate()} disabled={simulate.isPending}><Play className="size-4" aria-hidden /> Run</Button>
          {simulate.error && <ErrorNote error={simulate.error} />}
          {simulate.data && (
            <div className="border-t border-slate-100 pt-3 text-sm">
              <p className="mb-2 font-medium">Goes to: {simulate.data.queue ?? "the default queue"}</p>
              <ol className="space-y-1">
                {simulate.data.steps.map((s, i) => {
                  const r = rules.data!.items.find((x) => x.id === s.rule_id);
                  return (
                    <li key={i} className="flex items-start gap-2">
                      {s.matched ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" aria-label="Matched" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-slate-400" aria-label="No match" />}
                      <span>Order {r?.priority_order ?? "?"} ({qname(r?.queue_id ?? null)}): {s.why}</span>
                    </li>
                  );
                })}
              </ol>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
