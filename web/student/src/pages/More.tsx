import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { AlertTriangle, BellOff, BookOpen, CalendarClock, ChevronRight, FileText, GraduationCap, HandCoins, LogOut, ShieldCheck, Star, Wallet } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { Notice } from "../components/Shell";
import { Button, Card, Empty, ErrorNote, Field, inputCls, Page, Spinner } from "../components/ui";
import { api, session } from "../lib/api";
import { dateTime, label, relative } from "../lib/format";
import { useLang, useT } from "../lib/i18n";
import type { Survey, SurveyQ } from "../lib/types";

/** The "More" tab: everything not in the bottom bar. */
export function MorePage() {
  const t = useT();
  const nav = useNavigate();
  const links = [
    { to: "/status/timetable", icon: CalendarClock, text: t("timetable") },
    { to: "/status/results", icon: BookOpen, text: t("results") },
    { to: "/status/fees", icon: Wallet, text: t("fees") },
    { to: "/status/funding", icon: HandCoins, text: t("funding") },
    { to: "/status/registration", icon: GraduationCap, text: t("registration") },
    { to: "/documents", icon: FileText, text: t("documents") },
    { to: "/notices", icon: BellOff, text: t("notices") },
    { to: "/surveys", icon: Star, text: t("surveys") },
    { to: "/profile", icon: ShieldCheck, text: t("profile") },
  ];
  return (
    <Page title={t("more")}>
      <ul className="divide-y divide-slate-100 overflow-hidden rounded-2xl bg-white shadow-card ring-1 ring-slate-200/80">
        {links.map((l) => (
          <li key={l.to}><Link to={l.to} className="flex min-h-14 items-center gap-3 px-4 hover:bg-slate-50"><l.icon className="size-5 text-brand-600" aria-hidden /><span className="flex-1">{l.text}</span><ChevronRight className="size-4 text-slate-400" aria-hidden /></Link></li>
        ))}
      </ul>
      <Button variant="secondary" className="w-full" onClick={async () => { await session.clear(); nav("/sign-in", { replace: true }); }}>
        <LogOut className="size-4" aria-hidden /> {t("signOut")}
      </Button>
    </Page>
  );
}

// ASSUMED: the topic list students can mute. Broadcast topics are free text on the server; these are the ones the seed uses.
const TOPICS = ["general", "fees", "funding", "exams", "registration", "events"];

/** S-12: notices feed with read state and topic muting (emergency notices cannot be muted). */
export function NoticesPage() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["notices"], queryFn: () => api<{ items: Notice[] }>("/me/notices") });
  const prefs = useQuery({ queryKey: ["prefs"], queryFn: () => api<Prefs>("/me/preferences") });
  const mark = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "read" | "dismiss" }) => api(`/me/notices/${id}`, { method: "POST", body: { action } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notices"] }),
  });
  const mute = useMutation({
    mutationFn: (muted: string[]) => api<Prefs>("/me/preferences", { method: "PUT", body: { muted_topics: muted } }),
    onSuccess: (p) => qc.setQueryData(["prefs"], p),
  });
  const muted = prefs.data?.muted_topics ?? [];
  return (
    <Page title={t("notices")} back>
      {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} onRetry={() => q.refetch()} /> : q.data!.items.length === 0 ? <Empty /> : (
        <ul className="space-y-3">
          {q.data!.items.map((n) => (
            <li key={n.id} className={clsx("rounded-2xl p-4 shadow-sm ring-1", n.emergency ? "bg-red-50 ring-red-300" : "bg-white ring-slate-200", !n.read && "border-l-4 border-brand-600")}>
              <div className="flex items-start gap-2">
                {n.emergency && <AlertTriangle className="size-5 shrink-0 text-red-700" aria-hidden />}
                <h2 className="flex-1 font-semibold">{n.title}</h2>
                <span className="text-xs text-slate-500">{relative(n.published_at)}</span>
              </div>
              <p className="mt-1 whitespace-pre-line text-sm">{n.body}</p>
              <div className="mt-2 flex gap-3 text-sm">
                <span className="text-xs text-slate-500">{label(n.topic)}{muted.includes(n.topic) && " (muted)"}</span>
                {!n.read && <button className="ml-auto font-medium text-brand-700" onClick={() => mark.mutate({ id: n.id, action: "read" })}>Mark as read</button>}
                <button className={clsx("font-medium text-slate-600", n.read && "ml-auto")} onClick={() => mark.mutate({ id: n.id, action: "dismiss" })}>Dismiss</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <Card title={t("mutedTopics")}>
        <p className="mb-2 text-sm text-slate-600">Muted topics still show here but are not sent to your phone. Emergency notices are always sent.</p>
        <div className="flex flex-wrap gap-2">
          {TOPICS.map((tp) => {
            const on = muted.includes(tp);
            return (
              <button key={tp} aria-pressed={on} disabled={mute.isPending || !prefs.data}
                onClick={() => mute.mutate(on ? muted.filter((x) => x !== tp) : [...muted, tp])}
                className={clsx("min-h-10 rounded-full px-3 text-sm ring-1", on ? "bg-slate-700 text-white ring-slate-700" : "bg-white ring-slate-300")}>
                {on && <BellOff className="mr-1 inline size-3.5" aria-hidden />}{label(tp)}
              </button>
            );
          })}
        </div>
      </Card>
    </Page>
  );
}

function Question({ q, value, onChange }: { q: SurveyQ; value: unknown; onChange: (v: unknown) => void }) {
  const o = q.options ?? {};
  if (q.kind === "scale") {
    const lo = o.min ?? 1, hi = o.max ?? 5;
    return (
      <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={q.prompt}>
        {Array.from({ length: hi - lo + 1 }, (_, i) => lo + i).map((n) => (
          <button key={n} type="button" role="radio" aria-checked={value === n} onClick={() => onChange(n)}
            className={clsx("size-11 rounded-full font-semibold ring-1", value === n ? "bg-brand-600 text-white ring-brand-600" : "bg-white ring-slate-300")}>{n}</button>
        ))}
      </div>
    );
  }
  if (q.kind === "single" || q.kind === "multi") {
    const multi = q.kind === "multi";
    const arr = (value as string[] | undefined) ?? [];
    return (
      <div className="space-y-1">
        {(o.choices ?? []).map((c) => (
          <label key={c} className="flex min-h-11 items-center gap-3 rounded-xl px-2 hover:bg-slate-50">
            <input type={multi ? "checkbox" : "radio"} name={q.id} className="size-5" checked={multi ? arr.includes(c) : value === c}
              onChange={(e) => onChange(multi ? (e.target.checked ? [...arr, c] : arr.filter((x) => x !== c)) : c)} />
            {c}
          </label>
        ))}
      </div>
    );
  }
  return <textarea className={`${inputCls} min-h-24`} maxLength={1000} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />;
}

/** S-13: pending surveys, one at a time; the notice says whether answers are anonymous. */
export function SurveysPage() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["surveys"], queryFn: () => api<{ items: Survey[] }>("/me/surveys/pending") });
  const [answers, setAnswers] = useState<Record<string, unknown>>({});
  const [done, setDone] = useState(false);
  const current = q.data?.items[0];
  const m = useMutation({
    mutationFn: () => api(`/me/surveys/${current!.id}/responses`, { method: "POST", body: { answers, invite_id: current!.invite_id ?? null } }),
    onSuccess: () => { setAnswers({}); setDone(true); qc.invalidateQueries({ queryKey: ["surveys"] }); },
  });
  return (
    <Page title={t("surveys")} back>
      {done && <p className="rounded-xl bg-emerald-50 p-3 text-sm text-emerald-900" role="status">Thank you for your feedback.</p>}
      {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} /> : !current ? <Empty /> : (
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); setDone(false); m.mutate(); }}>
          <Card title={current.title}>
            <p className="text-sm text-slate-600">{current.notice}</p>
          </Card>
          {current.questions.map((qq) => (
            <fieldset key={qq.id} className="space-y-2">
              <legend className="mb-2 font-medium">{qq.prompt}{qq.required && <span className="text-red-700"> *</span>}</legend>
              <Question q={qq} value={answers[qq.id]} onChange={(v) => setAnswers((a) => ({ ...a, [qq.id]: v }))} />
            </fieldset>
          ))}
          {m.error ? <ErrorNote error={m.error} /> : null}
          <Button type="submit" className="w-full" disabled={m.isPending}>{t("submit")}</Button>
        </form>
      )}
    </Page>
  );
}

type Prefs = { language: "en" | "zu"; preferred_channel: string; quiet_start: string | null; quiet_end: string | null; muted_topics: string[] };
type Consent = { purpose: string; channel: string; granted: boolean; decided_at: string };
type Identity = { id: string; channel: string; number: string; status: string; verified_at: string | null };

const PURPOSES: [string, string][] = [["service", "Updates about my studies and requests"], ["marketing", "College news and events"], ["research", "Research surveys"]];
const CHANNELS: [string, string][] = [["whatsapp", "WhatsApp"], ["sms", "SMS"], ["email", "Email"], ["push", "App"]];

/** S-14: language, channel, quiet hours, consents per purpose and channel, and linked numbers (POPIA). */
export function ProfilePage() {
  const t = useT();
  const qc = useQueryClient();
  const { setLang } = useLang();
  const prefs = useQuery({ queryKey: ["prefs"], queryFn: () => api<Prefs>("/me/preferences") });
  const consents = useQuery({ queryKey: ["consents"], queryFn: () => api<{ items: Consent[] }>("/me/consents") });
  const ids = useQuery({ queryKey: ["identities"], queryFn: () => api<{ items: Identity[] }>("/me/identities") });
  const save = useMutation({
    mutationFn: (p: Partial<Prefs>) => api<Prefs>("/me/preferences", { method: "PUT", body: p }),
    onSuccess: (p) => { qc.setQueryData(["prefs"], p); setLang(p.language); },
  });
  const consent = useMutation({
    mutationFn: ({ purpose, channel, granted }: { purpose: string; channel: string; granted: boolean }) =>
      api(`/me/consents/${purpose}/${channel}`, { method: "PUT", body: { granted } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["consents"] }),
  });
  const unlink = useMutation({
    mutationFn: (id: string) => api(`/me/identities/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["identities"] }),
  });
  const granted = (pu: string, ch: string) => consents.data?.items.find((c) => c.purpose === pu && c.channel === ch)?.granted ?? false;
  const p = prefs.data;
  return (
    <Page title={t("profile")} back>
      {prefs.error ? <ErrorNote error={prefs.error} /> : null}
      {save.error ? <ErrorNote error={save.error} /> : null}
      {!p ? <Spinner /> : (
        <Card>
          <div className="space-y-4">
            <Field label={t("language")}>
              <select className={inputCls} value={p.language} onChange={(e) => save.mutate({ language: e.target.value as "en" | "zu" })}>
                <option value="en">English</option><option value="zu">isiZulu</option>
              </select>
            </Field>
            <Field label={t("preferredChannel")}>
              <select className={inputCls} value={p.preferred_channel} onChange={(e) => save.mutate({ preferred_channel: e.target.value })}>
                {CHANNELS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </Field>
            <QuietHours p={p} onSave={(a, b) => save.mutate({ quiet_start: a, quiet_end: b })} />
          </div>
        </Card>
      )}
      <Card title={t("consents")}>
        {consents.isPending ? <Spinner /> : consents.error ? <ErrorNote error={consents.error} /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr><th className="py-2 text-left font-medium text-slate-600">Purpose</th>{CHANNELS.map(([k, v]) => <th key={k} className="px-1 py-2 font-medium text-slate-600">{v}</th>)}</tr></thead>
              <tbody>
                {PURPOSES.map(([pu, text]) => (
                  <tr key={pu} className="border-t border-slate-100">
                    <td className="py-2 pr-2">{text}</td>
                    {CHANNELS.map(([ch, chName]) => (
                      <td key={ch} className="text-center">
                        <input type="checkbox" className="size-5" aria-label={`${text} by ${chName}`} checked={granted(pu, ch)} disabled={consent.isPending}
                          onChange={(e) => consent.mutate({ purpose: pu, channel: ch, granted: e.target.checked })} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-xs text-slate-500">You can change these at any time. Replying STOP on WhatsApp or SMS also opts you out of that channel.</p>
          </div>
        )}
      </Card>
      <Card title={t("linkedNumbers")}>
        {ids.isPending ? <Spinner /> : ids.error ? <ErrorNote error={ids.error} /> : ids.data!.items.length === 0 ? <Empty /> : (
          <ul className="divide-y divide-slate-100 text-sm">
            {ids.data!.items.map((i) => (
              <li key={i.id} className="flex items-center gap-2 py-2">
                <span className="flex-1">{CHANNELS.find(([k]) => k === i.channel)?.[1] ?? i.channel} · <span className="font-mono">{i.number}</span>{i.verified_at && <span className="text-xs text-slate-500"> · verified {dateTime(i.verified_at)}</span>}</span>
                <Button variant="ghost" disabled={unlink.isPending} onClick={() => { if (window.confirm("Unlink this number? You will need to verify it again to chat from it.")) unlink.mutate(i.id); }}>{t("unlink")}</Button>
              </li>
            ))}
          </ul>
        )}
        {unlink.error ? <ErrorNote error={unlink.error} /> : null}
      </Card>
    </Page>
  );
}

function QuietHours({ p, onSave }: { p: Prefs; onSave: (a: string | null, b: string | null) => void }) {
  const t = useT();
  const [a, setA] = useState(p.quiet_start?.slice(0, 5) ?? "");
  const [b, setB] = useState(p.quiet_end?.slice(0, 5) ?? "");
  return (
    <Field label={t("quietHours")} hint="No non-urgent messages between these times.">
      <div className="flex items-center gap-2">
        <input type="time" className={inputCls} value={a} onChange={(e) => setA(e.target.value)} aria-label="Quiet hours start" />
        <span>to</span>
        <input type="time" className={inputCls} value={b} onChange={(e) => setB(e.target.value)} aria-label="Quiet hours end" />
        <Button variant="secondary" type="button" onClick={() => onSave(a || null, b || null)}>Save</Button>
      </div>
    </Field>
  );
}

/** Knowledge article linked from a chat citation. */
export function HelpArticlePage() {
  const { slug } = useParams();
  const { lang } = useLang();
  const q = useQuery({ queryKey: ["article", slug, lang], queryFn: () => api<{ title: string; body_md: string; updated_at?: string }>(`/knowledge/articles/${slug}`, { query: { language: lang } }) });
  return (
    <Page title={q.data?.title ?? "Help"} back>
      {q.isPending ? <Spinner /> : q.error ? <ErrorNote error={q.error} /> : (
        <Card><div className="whitespace-pre-line text-[15px] leading-relaxed">{q.data!.body_md}</div></Card>
      )}
    </Page>
  );
}
