import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import { useState } from "react";
import { useMe } from "../components/Layout";
import { Badge, Button, Empty, ErrorNote, Field, Spinner, inputCls } from "../components/ui";
import { api } from "../lib/api";

type Canned = { id: string; title: string; body_md: string; language: string; category: string | null; shared: boolean; usage_count: number };

/** A-06: canned replies. Placeholders {{student.first_name}}, {{ticket.ref}} and {{agent.name}} are filled on insert. */
export function CannedPage() {
  const qc = useQueryClient();
  const me = useMe();
  const isSup = me.data?.roles.includes("supervisor") ?? false;
  const [q, setQ] = useState("");
  const list = useQuery({ queryKey: ["canned", q], queryFn: () => api<{ items: Canned[] }>("/canned-responses", { query: { q } }) });
  const [form, setForm] = useState({ title: "", body_md: "", language: "en", shared: false });
  const create = useMutation({
    mutationFn: () => api("/canned-responses", { method: "POST", body: form }),
    onSuccess: () => { setForm({ title: "", body_md: "", language: "en", shared: false }); qc.invalidateQueries({ queryKey: ["canned"] }); },
  });

  return (
    <div className="scroll-thin grid h-full gap-6 overflow-y-auto p-6 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <section>
        <h1 className="mb-3 text-xl font-semibold">Canned replies</h1>
        <div className="relative mb-3">
          <Search className="absolute top-2 left-2 size-4 text-slate-400" aria-hidden />
          <input className={`${inputCls} pl-8`} placeholder="Search titles and text" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search canned replies" />
        </div>
        {list.isLoading && <Spinner />}
        {list.error && <ErrorNote error={list.error} />}
        {list.data?.items.length === 0 && <Empty title="No canned replies match" />}
        <ul className="space-y-2">
          {list.data?.items.map((c) => (
            <li key={c.id} className="rounded-lg bg-white p-3 ring-1 ring-slate-200">
              <div className="flex items-center gap-2">
                <span className="font-medium">{c.title}</span>
                <Badge>{c.language === "zu" ? "isiZulu" : "English"}</Badge>
                {c.shared ? <Badge tone="blue">Team</Badge> : <Badge>Mine</Badge>}
                <span className="ml-auto text-xs text-slate-500">Used {c.usage_count} times</span>
              </div>
              <p className="mt-1 whitespace-pre-line text-sm text-slate-700">{c.body_md}</p>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h2 className="mb-3 font-semibold">New canned reply</h2>
        <div className="space-y-3 rounded-lg bg-white p-4 ring-1 ring-slate-200">
          <Field label="Title"><input className={inputCls} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
          <Field label="Text" hint="You can use {{student.first_name}}, {{ticket.ref}} and {{agent.name}}.">
            <textarea className={`${inputCls} min-h-32`} value={form.body_md} onChange={(e) => setForm({ ...form, body_md: e.target.value })} />
          </Field>
          <Field label="Language"><select className={inputCls} value={form.language} onChange={(e) => setForm({ ...form, language: e.target.value })}><option value="en">English</option><option value="zu">isiZulu</option></select></Field>
          {isSup && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.shared} onChange={(e) => setForm({ ...form, shared: e.target.checked })} /> Share with the team</label>}
          {create.error && <p className="text-sm text-red-700">{(create.error as Error).message}</p>}
          <Button disabled={form.title.length < 2 || !form.body_md || create.isPending} onClick={() => create.mutate()}><Plus className="size-4" aria-hidden /> Save</Button>
        </div>
      </section>
    </div>
  );
}
