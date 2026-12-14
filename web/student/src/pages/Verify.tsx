import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, ShieldAlert, XCircle } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { Button, Spinner, inputCls } from "../components/ui";
import { api, ApiError } from "../lib/api";
import { date } from "../lib/format";

type Result = { valid: boolean; status: string; document_type: string; issued_on: string; document_id: string; sha256: string; revoked_on?: string };

/** Public verification page for third parties (FR-CC-DR-07). Shows only what is needed to trust the document. */
export function VerifyPage() {
  const { code } = useParams();
  const nav = useNavigate();
  const [input, setInput] = useState(code ?? "");
  const q = useQuery({
    queryKey: ["verify", code],
    queryFn: () => api<Result>(`/public/documents/verify/${encodeURIComponent(code!)}`),
    enabled: !!code,
    retry: false,
  });
  const notFound = q.error instanceof ApiError && q.error.status === 404;
  return (
    <div className="mx-auto max-w-md space-y-4 px-6 py-10">
      <div className="flex items-center gap-3"><img src="/icon.svg" alt="" className="size-10" /><h1 className="text-xl font-bold">Verify a College document</h1></div>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (input.trim()) nav(`/verify/${input.trim()}`); }}>
        <input className={inputCls} placeholder="Verification code" aria-label="Verification code" value={input} onChange={(e) => setInput(e.target.value)} />
        <Button type="submit">Check</Button>
      </form>
      {!!code && q.isPending && <Spinner />}
      {notFound && (
        <div className="flex gap-3 rounded-2xl bg-red-50 p-4 text-red-900 ring-1 ring-red-200"><XCircle className="size-6 shrink-0" aria-hidden /><p>We could not find a document with this code. Check the code, or contact the College.</p></div>
      )}
      {q.error && !notFound ? <p className="text-sm text-red-700">{(q.error as Error).message}</p> : null}
      {q.data && (
        <div className={`rounded-2xl p-4 ring-1 ${q.data.valid ? "bg-emerald-50 ring-emerald-200" : "bg-amber-50 ring-amber-300"}`}>
          <div className="flex items-center gap-2 text-lg font-semibold">
            {q.data.valid ? <CheckCircle2 className="size-6 text-emerald-700" aria-hidden /> : <ShieldAlert className="size-6 text-amber-700" aria-hidden />}
            {q.data.valid ? "This document is genuine" : "This document has been revoked"}
          </div>
          <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
            <dt className="text-slate-600">Document</dt><dd>{q.data.document_type}</dd>
            <dt className="text-slate-600">Issued on</dt><dd>{date(q.data.issued_on)}</dd>
            {q.data.revoked_on && <><dt className="text-slate-600">Revoked on</dt><dd>{date(q.data.revoked_on)}</dd></>}
            <dt className="text-slate-600">Fingerprint</dt><dd className="break-all font-mono text-xs">{q.data.sha256}</dd>
          </dl>
          <p className="mt-3 text-xs text-slate-600">Compare the details with the document you were given. The student's personal details are not shown here.</p>
        </div>
      )}
    </div>
  );
}
