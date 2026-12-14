import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, Plus, Star } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useOnline } from "../components/Shell";
import { Button, Card, Empty, ErrorNote, Field, inputCls, Page, Pill, Spinner } from "../components/ui";
import { api, ApiError, newKey } from "../lib/api";
import { dateTime, label, relative } from "../lib/format";
import { useT } from "../lib/i18n";
import { enqueue } from "../lib/offline";
import type { Ticket } from "../lib/types";

// Mirrors ticketing.CATEGORIES on the server.
export const CATEGORIES: [string, string][] = [
  ["registration", "Registration"], ["fees", "Fees and accounts"], ["funding", "Funding (NSFAS and bursaries)"],
  ["stipends", "Stipends and allowances"], ["results", "Results and assessments"], ["timetable", "Timetable and venues"],
  ["documents", "Documents"], ["accommodation", "Accommodation"], ["wellbeing", "Wellbeing and counselling"],
  ["technical", "Technical access"], ["complaints", "Complaints and compliments"], ["other", "Other"],
];

const tone = (s: string) => (["resolved", "closed"].includes(s) ? "green" : s === "pending_student" ? "amber" : "blue");

/** S-09: my requests. */
export function RequestsPage() {
  const t = useT();
  const q = useQuery({ queryKey: ["tickets", "all"], queryFn: () => api<{ items: Ticket[] }>("/me/tickets") });
  return (
    <Page title={t("myRequests")} action={<Link to="/requests/new" className="inline-flex min-h-11 items-center gap-1 rounded-xl bg-brand-600 px-3 text-sm font-semibold text-white"><Plus className="size-4" aria-hidden />{t("newRequest")}</Link>}>
      {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : q.data!.items.length === 0 ? <Empty /> : (
        <ul className="divide-y divide-slate-100 overflow-hidden rounded-2xl bg-white shadow-card ring-1 ring-slate-200/80">
          {q.data!.items.map((x) => (
            <li key={x.id}>
              <Link to={`/requests/${x.id}`} className="flex items-center gap-3 p-4 hover:bg-slate-50">
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">{x.subject}</div>
                  <div className="text-xs text-slate-500">{x.ref} · {relative(x.updated_at)}</div>
                </div>
                <Pill tone={tone(x.status)}>{x.status === "pending_student" ? "Waiting for you" : label(x.status)}</Pill>
                <ChevronRight className="size-4 text-slate-400" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}

/** New request. Offline, the draft goes to the encrypted outbox and is sent on reconnect (section 9.3). */
export function NewRequestPage() {
  const t = useT();
  const nav = useNavigate();
  const online = useOnline();
  const qc = useQueryClient();
  const [category, setCategory] = useState("other");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [key] = useState(newKey);
  const [dup, setDup] = useState<{ id: string; ref: string } | null>(null);
  const m = useMutation({
    mutationFn: async () => {
      const payload = { category, subject: subject.trim(), body: body.trim() };
      if (!online) {
        await enqueue({ kind: "ticket", label: payload.subject, path: "/me/tickets", method: "POST", body: payload, idempotencyKey: key });
        return { queued: true as const };
      }
      try {
        return await api<Ticket & { possible_duplicate: { id: string; ref: string } | null }>("/me/tickets", { method: "POST", body: payload, headers: { "Idempotency-Key": key } });
      } catch (e) {
        if (e instanceof ApiError && e.status === 0) {
          await enqueue({ kind: "ticket", label: payload.subject, path: "/me/tickets", method: "POST", body: payload, idempotencyKey: key });
          return { queued: true as const };
        }
        throw e;
      }
    },
    onSuccess: (r) => {
      if ("queued" in r) return nav("/requests");
      qc.invalidateQueries({ queryKey: ["tickets"] });
      if (r.possible_duplicate) setDup(r.possible_duplicate);
      else nav(`/requests/${r.id}`, { replace: true });
    },
  });
  const fieldErr = (f: string) => (m.error instanceof ApiError ? m.error.problem.errors?.find((x) => x.field.endsWith(f))?.message : undefined);

  if (dup) {
    return (
      <Page title={t("newRequest")} back>
        <Card>
          <p className="text-sm">Your request was logged. You also have an open request in this category, <b>{dup.ref}</b>. The help desk may combine them.</p>
          <div className="mt-3 flex gap-2"><Button onClick={() => nav("/requests", { replace: true })}>{t("myRequests")}</Button></div>
        </Card>
      </Page>
    );
  }
  return (
    <Page title={t("newRequest")} back>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <Field label={t("category")}>
          <select className={inputCls} value={category} onChange={(e) => setCategory(e.target.value)}>
            {CATEGORIES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Field>
        <Field label={t("subject")} error={fieldErr("subject")} hint="At least 5 characters">
          <input className={inputCls} required minLength={5} maxLength={120} value={subject} onChange={(e) => setSubject(e.target.value)} />
        </Field>
        <Field label={t("details")} error={fieldErr("body")} hint="Do not include passwords or banking PINs.">
          <textarea className={`${inputCls} min-h-36`} required maxLength={4000} value={body} onChange={(e) => setBody(e.target.value)} />
        </Field>
        {m.error && !fieldErr("subject") && !fieldErr("body") ? <ErrorNote error={m.error} /> : null}
        {!online && <p className="text-sm text-amber-800">{t("queued")}</p>}
        <Button type="submit" className="w-full" disabled={m.isPending}>{t("submit")}</Button>
      </form>
    </Page>
  );
}

type Detail = Ticket & { messages: { id: string; author_type: string; body: string; created_at: string }[] };

/** Request detail: public conversation, reply, and rating once resolved (FR-CC-TK-09). */
export function RequestDetailPage() {
  const t = useT();
  const { id } = useParams();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["tickets", id], queryFn: () => api<Detail>(`/me/tickets/${id}`) });
  const [reply, setReply] = useState("");
  const [score, setScore] = useState(0);
  const [comment, setComment] = useState("");
  const send = useMutation({
    mutationFn: () => api(`/me/tickets/${id}/messages`, { method: "POST", body: { body: reply.trim() } }),
    onSuccess: () => { setReply(""); qc.invalidateQueries({ queryKey: ["tickets"] }); },
  });
  const rate = useMutation({
    mutationFn: () => api(`/me/tickets/${id}/rating`, { method: "POST", body: { score, comment: comment.trim() || null } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tickets"] }),
  });
  if (q.isPending) return <Spinner />;
  if (q.error) return <Page title={t("requests")} back><ErrorNote error={q.error} onRetry={() => q.refetch()} /></Page>;
  const d = q.data!;
  const closed = ["resolved", "closed"].includes(d.status);
  return (
    <Page title={d.ref} back>
      <Card>
        <div className="flex items-start gap-2">
          <h2 className="flex-1 font-semibold">{d.subject}</h2>
          <Pill tone={tone(d.status)}>{d.status === "pending_student" ? "Waiting for you" : label(d.status)}</Pill>
        </div>
        <p className="text-xs text-slate-500">{CATEGORIES.find(([k]) => k === d.category)?.[1] ?? d.category} · logged {dateTime(d.created_at)}</p>
      </Card>
      <ol className="space-y-3">
        {d.messages.map((m) => (
          <li key={m.id} className={m.author_type === "student" ? "ml-8 rounded-2xl bg-brand-50 p-3" : "mr-8 rounded-2xl bg-white p-3 ring-1 ring-slate-200"}>
            <div className="mb-1 text-xs font-semibold text-slate-600">{m.author_type === "student" ? "You" : m.author_type === "system" ? "Update" : "Help desk"} · {dateTime(m.created_at)}</div>
            <p className="whitespace-pre-line text-sm">{m.body}</p>
          </li>
        ))}
      </ol>
      {d.status !== "closed" && (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (reply.trim()) send.mutate(); }}>
          <Field label={t("reply")}>
            <textarea className={`${inputCls} min-h-24`} maxLength={4000} value={reply} onChange={(e) => setReply(e.target.value)} />
          </Field>
          {send.error ? <ErrorNote error={send.error} /> : null}
          <Button type="submit" disabled={!reply.trim() || send.isPending}>{t("send")}</Button>
          {d.status === "resolved" && <p className="text-xs text-slate-500">Replying reopens a resolved request.</p>}
        </form>
      )}
      {closed && (
        <Card title={t("rate")}>
          {d.satisfaction ? (
            <p className="text-sm">Thank you. You rated this {d.satisfaction} out of 5.</p>
          ) : (
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (score) rate.mutate(); }}>
              <div className="flex gap-1" role="radiogroup" aria-label={t("rate")}>
                {[1, 2, 3, 4, 5].map((n) => (
                  <button key={n} type="button" role="radio" aria-checked={score === n} aria-label={`${n} out of 5`} onClick={() => setScore(n)} className="p-1.5">
                    <Star className={`size-8 ${n <= score ? "fill-amber-400 text-amber-500" : "text-slate-300"}`} aria-hidden />
                  </button>
                ))}
              </div>
              <textarea className={`${inputCls} min-h-20`} placeholder="Anything to add? (optional)" maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} />
              {rate.error ? <ErrorNote error={rate.error} /> : null}
              <Button type="submit" disabled={!score || rate.isPending}>{t("submit")}</Button>
            </form>
          )}
        </Card>
      )}
    </Page>
  );
}
