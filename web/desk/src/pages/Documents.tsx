import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { FileSearch, Paperclip } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Empty, ErrorNote, Field, Spinner, inputCls } from "../components/ui";
import { API, api, session } from "../lib/api";
import { dateTime, label, money } from "../lib/format";

type Req = {
  id: string; ref: string; status: string; document_type: string; purpose: string | null; fee: string; payment_ref: string | null;
  decision_code: string | null; decision_reason: string | null; due_at: string | null; created_at: string; evidence_count: number;
  student: string | null; student_number: string | null; evidence_file_ids: string[]; verification_code: string | null;
};

const TABS: [string, string][] = [
  ["in_review", "To review"], ["awaiting_payment", "Awaiting payment"], ["fulfilling", "Being prepared"],
  ["issued", "Issued"], ["rejected", "Rejected"], ["revoked", "Revoked"],
];
// Mirrors documents.REJECT_CODES on the server.
const REJECT: [string, string][] = [
  ["not_eligible", "Not eligible"], ["evidence_missing", "Evidence missing"], ["evidence_unclear", "Evidence unclear"],
  ["duplicate", "Duplicate request"], ["outstanding_fees", "Outstanding fees"], ["other", "Other"],
];

/** Opens evidence with the staff token. Every view is audited on the server (section 10.4). */
async function openEvidence(requestId: string, fileId: string) {
  const w = window.open("", "_blank");
  const res = await fetch(`${API}/document-requests/${requestId}/evidence/${fileId}`, { headers: { Authorization: `Bearer ${session.token()}` } });
  if (!res.ok) { w?.close(); throw new Error("The file could not be opened."); }
  const url = URL.createObjectURL(await res.blob());
  if (w) w.location.href = url;
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Document officer worklist (FR-CC-DR-03..06): review evidence, approve or reject with a reason, revoke issued documents. */
export function DocumentsPage() {
  const qc = useQueryClient();
  const [tab, setTab] = useState("in_review");
  const [selected, setSelected] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["doc-requests", tab], queryFn: () => api<{ items: Req[] }>("/document-requests", { query: { status: tab } }) });
  const r = q.data?.items.find((x) => x.id === selected) ?? null;
  const [rejectCode, setRejectCode] = useState("evidence_unclear");
  const [message, setMessage] = useState("");
  const [reason, setReason] = useState("");
  const [fileErr, setFileErr] = useState<string | null>(null);
  const done = () => { setMessage(""); setReason(""); setSelected(null); qc.invalidateQueries({ queryKey: ["doc-requests"] }); };
  const decide = useMutation({
    mutationFn: (approve: boolean) => api(`/document-requests/${r!.id}/decision`, {
      method: "POST", body: approve ? { decision: "approve", message: message.trim() || null } : { decision: "reject", code: rejectCode, message: message.trim() || null },
    }),
    onSuccess: done,
  });
  const revoke = useMutation({ mutationFn: () => api(`/document-requests/${r!.id}/revoke`, { method: "POST", body: { reason: reason.trim() } }), onSuccess: done });
  const overdue = (x: Req) => x.due_at && new Date(x.due_at).getTime() < Date.now() && ["in_review", "fulfilling"].includes(x.status);

  return (
    <div className="grid h-full min-h-0 lg:grid-cols-[minmax(0,1fr)_26rem]">
      <section className="scroll-thin min-h-0 overflow-y-auto p-6">
        <h1 className="mb-3 text-xl font-semibold">Document requests</h1>
        <div className="mb-4 flex flex-wrap gap-1" role="tablist">
          {TABS.map(([k, v]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => { setTab(k); setSelected(null); }}
              className={clsx("rounded-md px-3 py-1.5 text-sm", tab === k ? "bg-slate-800 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50")}>{v}</button>
          ))}
        </div>
        {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : q.data!.items.length === 0 ? <Empty title="Nothing here" /> : (
          <ul className="divide-y divide-slate-100 overflow-hidden rounded-lg bg-white ring-1 ring-slate-200">
            {q.data!.items.map((x) => (
              <li key={x.id}>
                <button onClick={() => setSelected(x.id)} className={clsx("flex w-full items-center gap-3 px-4 py-3 text-left text-sm hover:bg-slate-50", selected === x.id && "bg-brand-50")}>
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">{x.document_type} <span className="font-normal text-slate-500">· {x.ref}</span></div>
                    <div className="text-xs text-slate-500">{x.student} ({x.student_number}) · requested {dateTime(x.created_at)}</div>
                  </div>
                  {x.evidence_count > 0 && <span className="flex items-center gap-0.5 text-xs text-slate-500"><Paperclip className="size-3.5" aria-hidden />{x.evidence_count}</span>}
                  {x.due_at && <span className={clsx("text-xs", overdue(x) ? "font-semibold text-red-700" : "text-slate-500")}>due {dateTime(x.due_at)}</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <aside className="scroll-thin min-h-0 overflow-y-auto border-l border-slate-200 bg-white p-5">
        {!r ? <Empty title="Choose a request"><FileSearch className="mx-auto mt-2 size-6 text-slate-400" aria-hidden /></Empty> : (
          <div className="space-y-4 text-sm">
            <div>
              <h2 className="text-lg font-semibold">{r.document_type}</h2>
              <p className="text-slate-600">{r.ref} · <Badge>{label(r.status)}</Badge></p>
            </div>
            <dl className="grid grid-cols-[8rem_1fr] gap-y-1">
              <dt className="text-slate-500">Student</dt><dd>{r.student} ({r.student_number})</dd>
              <dt className="text-slate-500">Purpose</dt><dd>{r.purpose ?? "-"}</dd>
              <dt className="text-slate-500">Fee</dt><dd>{Number(r.fee) > 0 ? money(r.fee) : "Free"}{r.payment_ref && <> · ref <span className="font-mono">{r.payment_ref}</span></>}</dd>
              <dt className="text-slate-500">Due</dt><dd>{dateTime(r.due_at)}</dd>
              {r.decision_code && <><dt className="text-slate-500">Decision</dt><dd>{label(r.decision_code)}{r.decision_reason && `: ${r.decision_reason}`}</dd></>}
            </dl>
            {r.evidence_file_ids.length > 0 && (
              <div>
                <h3 className="mb-1 font-medium">Evidence</h3>
                <ul className="space-y-1">
                  {r.evidence_file_ids.map((f, i) => (
                    <li key={f}><button className="flex items-center gap-1 text-brand-700 underline" onClick={() => { setFileErr(null); openEvidence(r.id, f).catch((e) => setFileErr((e as Error).message)); }}><Paperclip className="size-3.5" aria-hidden />File {i + 1}</button></li>
                  ))}
                </ul>
                <p className="mt-1 text-xs text-slate-500">Opening a file is recorded in the audit log.</p>
                {fileErr && <p className="text-red-700">{fileErr}</p>}
              </div>
            )}
            {r.status === "in_review" && (
              <div className="space-y-3 rounded-lg bg-slate-50 p-3">
                <Field label="Message to the student (optional for approval)">
                  <textarea className={`${inputCls} min-h-20`} maxLength={1000} value={message} onChange={(e) => setMessage(e.target.value)} />
                </Field>
                <Field label="Reason if rejecting">
                  <select className={inputCls} value={rejectCode} onChange={(e) => setRejectCode(e.target.value)}>{REJECT.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
                </Field>
                {decide.error && <ErrorNote error={decide.error} />}
                <div className="flex gap-2">
                  <Button disabled={decide.isPending} onClick={() => decide.mutate(true)}>Approve</Button>
                  <Button variant="danger" disabled={decide.isPending} onClick={() => decide.mutate(false)}>Reject</Button>
                </div>
              </div>
            )}
            {r.status === "issued" && (
              <div className="space-y-2 rounded-lg bg-red-50 p-3">
                <Field label="Revoke this document" hint="The verification page will show it as revoked from now on.">
                  <input className={inputCls} placeholder="Reason" value={reason} onChange={(e) => setReason(e.target.value)} />
                </Field>
                {revoke.error && <ErrorNote error={revoke.error} />}
                <Button variant="danger" disabled={reason.trim().length < 3 || revoke.isPending} onClick={() => { if (window.confirm("Revoke this document? This cannot be undone.")) revoke.mutate(); }}>Revoke</Button>
              </div>
            )}
            {r.status === "awaiting_payment" && <p className="text-slate-600">Waiting for the finance system to confirm payment of reference <span className="font-mono">{r.payment_ref}</span>. It moves on by itself.</p>}
          </div>
        )}
      </aside>
    </div>
  );
}
