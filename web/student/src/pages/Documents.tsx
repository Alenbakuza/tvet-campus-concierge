import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileCheck2, Paperclip, Plus, Zap } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Button, Card, Empty, ErrorNote, Field, inputCls, Page, Pill, Spinner } from "../components/ui";
import { api, download, newKey } from "../lib/api";
import { dateTime, label, money } from "../lib/format";
import { useT } from "../lib/i18n";
import type { DocRequest, DocType } from "../lib/types";

const tone = (s: string) => (s === "issued" ? "green" : s === "rejected" || s === "revoked" ? "red" : s === "awaiting_payment" || s === "more_info" ? "amber" : "blue");

/** S-11: my document requests with status, payment reference and download. */
export function DocumentsPage() {
  const t = useT();
  const q = useQuery({ queryKey: ["documents"], queryFn: () => api<{ items: DocRequest[] }>("/me/document-requests") });
  const [err, setErr] = useState<unknown>(null);
  return (
    <Page title={t("documents")} action={<Link to="/documents/new" className="inline-flex min-h-11 items-center gap-1 rounded-xl bg-brand-600 px-3 text-sm font-semibold text-white"><Plus className="size-4" aria-hidden />{t("requestDocument")}</Link>}>
      {err ? <ErrorNote error={err} /> : null}
      {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : q.data!.items.length === 0 ? <Empty /> : (
        <ul className="grid gap-3 lg:grid-cols-2">
          {q.data!.items.map((r) => (
            <li key={r.id} className="rounded-2xl bg-white p-4 shadow-card ring-1 ring-slate-200/80">
              <div className="flex items-center gap-2"><span className="flex-1 font-semibold">{r.document_type}</span><Pill tone={tone(r.status)}>{label(r.status)}</Pill></div>
              <p className="text-xs text-slate-500">{r.ref} · {dateTime(r.created_at)}</p>
              <p className="mt-1 text-sm">{r.status_text}</p>
              {r.payment_ref && (
                <p className="mt-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Pay {money(r.fee)} with reference <b className="font-mono">{r.payment_ref}</b>. We start as soon as the payment shows.</p>
              )}
              {r.decision_reason && <p className="mt-2 rounded-lg bg-slate-50 p-3 text-sm">{r.decision_reason}</p>}
              {r.download && (
                <div className="mt-3 flex flex-wrap items-center gap-3">
                  <Button variant="secondary" onClick={() => download(`/me/document-requests/${r.id}/download`, `${r.ref}.pdf`).catch(setErr)}>
                    <Download className="size-4" aria-hidden /> {t("download")}
                  </Button>
                  {r.verification_code && <span className="text-xs text-slate-500">Verification code <span className="font-mono">{r.verification_code}</span></span>}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}

/** Request a document: eligibility shown up front, evidence uploaded before submitting. */
export function NewDocumentPage() {
  const t = useT();
  const nav = useNavigate();
  const qc = useQueryClient();
  const types = useQuery({ queryKey: ["document-types"], queryFn: () => api<{ items: DocType[] }>("/document-types") });
  const [type, setType] = useState<DocType | null>(null);
  const [purpose, setPurpose] = useState("");
  const [files, setFiles] = useState<{ id: string; filename: string }[]>([]);
  const [key] = useState(newKey);
  const upload = useMutation({
    mutationFn: (f: File) => {
      const form = new FormData();
      form.append("file", f);
      return api<{ id: string; filename: string }>("/me/files", { method: "POST", form });
    },
    onSuccess: (f) => setFiles((l) => [...l, f]),
  });
  const submit = useMutation({
    mutationFn: () => api<DocRequest>("/me/document-requests", {
      method: "POST", headers: { "Idempotency-Key": key },
      body: { document_type_id: type!.id, purpose: purpose.trim() || null, evidence_file_ids: files.map((f) => f.id) },
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["documents"] }); nav("/documents", { replace: true }); },
  });

  if (types.isPending) return <Spinner />;
  return (
    <Page title={t("requestDocument")} back>
      {types.error ? <ErrorNote error={types.error} /> : null}
      {!type ? (
        <ul className="grid gap-3 lg:grid-cols-2">
          {types.data?.items.map((d) => (
            <li key={d.id}>
              <button disabled={d.eligible === false} onClick={() => setType(d)}
                className="w-full rounded-2xl bg-white p-4 text-left shadow-card ring-1 ring-slate-200/80 enabled:transition duration-200 hover:-translate-y-0.5 hover:shadow-lift hover:ring-brand-500 disabled:opacity-70">
                <div className="flex items-center gap-2">
                  <FileCheck2 className="size-5 text-brand-600" aria-hidden />
                  <span className="flex-1 font-semibold">{d.name}</span>
                  {d.instant && <Pill tone="green"><Zap className="mr-0.5 inline size-3" aria-hidden />Instant</Pill>}
                </div>
                {d.description && <p className="mt-1 text-sm text-slate-600">{d.description}</p>}
                <p className="mt-1 text-xs text-slate-500">{Number(d.fee) > 0 ? money(d.fee) : "Free"}{!d.instant && ` · usually within ${Math.ceil(d.turnaround_hours / 24)} working days`}</p>
                {d.eligible === false && <p className="mt-1 text-sm text-red-700">Not available to you: {d.reasons?.join("; ")}</p>}
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit.mutate(); }}>
          <Card>
            <div className="flex items-center gap-2"><b className="flex-1">{type.name}</b><button type="button" className="text-sm text-brand-700 underline" onClick={() => { setType(null); setFiles([]); }}>Change</button></div>
            <p className="text-sm text-slate-600">{Number(type.fee) > 0 ? `Fee ${money(type.fee)}, paid after approval with a reference we give you.` : "Free"}</p>
          </Card>
          <Field label="What do you need it for? (optional)">
            <input className={inputCls} maxLength={300} value={purpose} onChange={(e) => setPurpose(e.target.value)} />
          </Field>
          {type.evidence_required.length > 0 && (
            <Field label={`Upload: ${type.evidence_required.map(label).join(", ")}`} hint="PDF, JPEG or PNG, up to 10 MB each. Files are scanned before anyone sees them.">
              <input type="file" accept="application/pdf,image/jpeg,image/png" className="block w-full text-sm file:mr-3 file:min-h-11 file:rounded-xl file:border-0 file:bg-brand-50 file:px-3 file:font-semibold file:text-brand-700"
                onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
            </Field>
          )}
          {upload.isPending && <Spinner label="Uploading" />}
          {upload.error ? <ErrorNote error={upload.error} /> : null}
          {files.length > 0 && (
            <ul className="space-y-1 text-sm">{files.map((f) => <li key={f.id} className="flex items-center gap-2"><Paperclip className="size-4" aria-hidden />{f.filename}</li>)}</ul>
          )}
          {submit.error ? <ErrorNote error={submit.error} /> : null}
          <Button type="submit" className="w-full" disabled={submit.isPending || upload.isPending || (type.evidence_required.length > 0 && files.length === 0)}>{t("submit")}</Button>
        </form>
      )}
    </Page>
  );
}
