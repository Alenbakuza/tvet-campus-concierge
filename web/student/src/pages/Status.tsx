import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";
import { AsAt, Button, Card, ErrorNote, Page, Pill, Spinner, Unavailable } from "../components/ui";
import { api, download } from "../lib/api";
import { date, dayKey, label, money, time, weekday } from "../lib/format";
import { useLang, useT } from "../lib/i18n";
import type { Fees, Funding, Registration, Results, Stipend, Timetable, Tool } from "../lib/types";

function useTool<T>(path: string) {
  return useQuery({ queryKey: ["status", path], queryFn: () => api<Tool<T>>(path) });
}

function Wrap<T>({ q, children }: { q: ReturnType<typeof useTool<T>>; children: (d: T, tool: Tool<T>) => React.ReactNode }) {
  if (q.isPending) return <Spinner />;
  if (q.error) return <ErrorNote error={q.error} onRetry={() => q.refetch()} />;
  const tool = q.data!;
  if (tool.outcome === "unavailable" || !tool.data) return <Unavailable onRetry={() => q.refetch()} />;
  return <>{children(tool.data, tool)}</>;
}

/** S-04: day view with changes marked. */
export function TimetablePage() {
  const t = useT();
  const { lang } = useLang();
  const q = useTool<Timetable>("/me/timetable");
  return (
    <Page title={t("timetable")} back wide>
      <Wrap q={q}>
        {(d, tool) => {
          const days = new Map<string, Timetable["sessions"]>();
          for (const s of d.sessions) days.set(dayKey(s.starts_at), [...(days.get(dayKey(s.starts_at)) ?? []), s]);
          return (
            <>
              <div className="grid gap-4 lg:grid-cols-2">
              {[...days.entries()].map(([k, sessions]) => (
                <Card key={k} title={weekday(sessions[0].starts_at, lang)}>
                  <ul className="divide-y divide-slate-100">
                    {sessions.map((s, i) => (
                      <li key={i} className="flex gap-3 py-2">
                        <div className="w-24 shrink-0 text-sm tabular-nums text-slate-600">{time(s.starts_at)} to {time(s.ends_at)}</div>
                        <div className="min-w-0">
                          <div className="font-medium">{s.subject} {s.changed && <Pill tone="amber">Changed</Pill>}</div>
                          <div className="text-sm text-slate-600">{s.venue} · {s.lecturer}</div>
                          {s.change_note && <div className="text-sm text-amber-800">{s.change_note}</div>}
                        </div>
                      </li>
                    ))}
                  </ul>
                </Card>
              ))}
              </div>
              <AsAt at={tool.as_at} source="Student information system" stale={tool.stale} onRefresh={() => q.refetch()} />
            </>
          );
        }}
      </Wrap>
    </Page>
  );
}

/** S-05: released results by period. */
export function ResultsPage() {
  const t = useT();
  const q = useTool<Results>("/me/results");
  return (
    <Page title={t("results")} back>
      <Wrap q={q}>
        {(d, tool) => (
          <>
            {[...d.periods].reverse().map((p) => (
              <Card key={p.period} title={p.period}>
                <ul className="divide-y divide-slate-100">
                  {p.subjects.map((s) => (
                    <li key={s.subject} className="py-2">
                      <div className="flex items-center gap-2">
                        <span className="flex-1 font-medium">{s.subject}</span>
                        <span className="text-lg font-semibold tabular-nums">{s.mark}%</span>
                        <Pill tone={s.outcome === "Pass" ? "green" : "red"}>{s.outcome}</Pill>
                      </div>
                      <div className="text-xs text-slate-500">{s.components.map(([n, m]) => `${n}: ${m}%`).join(" · ")}</div>
                    </li>
                  ))}
                </ul>
              </Card>
            ))}
            <AsAt at={tool.as_at} source="Student information system" stale={tool.stale} onRefresh={() => q.refetch()} />
          </>
        )}
      </Wrap>
    </Page>
  );
}

/** S-06: balance, payments, payment reference and statement. */
export function FeesPage() {
  const t = useT();
  const q = useTool<Fees>("/me/fees");
  const [err, setErr] = useState<unknown>(null);
  return (
    <Page title={t("fees")} back>
      <Wrap q={q}>
        {(d, tool) => (
          <>
            <Card>
              <div className="text-sm text-slate-600">Balance</div>
              <div className="text-3xl font-bold tabular-nums">{money(d.balance)}</div>
              <div className="mt-1 text-sm">{money(d.due_amount)} due by <b>{date(d.due_date)}</b></div>
              <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm">Payment reference: <b className="font-mono">{d.payment_reference}</b></div>
              <AsAt at={tool.as_at} source="Finance system" stale={tool.stale} onRefresh={() => q.refetch()} />
            </Card>
            <Card title="Recent payments">
              <ul className="divide-y divide-slate-100 text-sm">
                {d.last_payments.map((p) => (
                  <li key={p.reference} className="flex py-2"><span className="flex-1">{date(p.paid_on)} · {p.reference}</span><span className="tabular-nums">{money(p.amount)}</span></li>
                ))}
              </ul>
            </Card>
            <Button variant="secondary" className="w-full" onClick={() => download("/me/fees/statement.pdf", "fee-statement.pdf").catch(setErr)}>
              <Download className="size-4" aria-hidden /> Download statement (PDF)
            </Button>
            {err ? <ErrorNote error={err} /> : null}
          </>
        )}
      </Wrap>
    </Page>
  );
}

/** S-07: funding status, outstanding actions and stipend payment date. No bank details are held or shown. */
export function FundingPage() {
  const t = useT();
  const f = useTool<Funding>("/me/funding");
  const s = useTool<Stipend>("/me/stipend");
  return (
    <Page title={t("funding")} back>
      <Wrap q={f}>
        {(d, tool) => (
          <Card title="Funding">
            <div className="font-semibold">{d.funder === "none" ? "No funder on record" : d.funder}</div>
            <Pill tone={d.status === "approved" ? "green" : "amber"}>{label(d.status)}</Pill>
            {d.outstanding_documents.length > 0 && (
              <div className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
                <b>Still needed:</b>
                <ul className="ml-5 list-disc">{d.outstanding_documents.map((x) => <li key={x}>{x}</li>)}</ul>
              </div>
            )}
            <AsAt at={tool.as_at} source="Funder" stale={tool.stale} onRefresh={() => f.refetch()} />
          </Card>
        )}
      </Wrap>
      <Wrap q={s}>
        {(d, tool) => (
          <Card title="Stipend">
            {d.status === "not_applicable" ? <p className="text-sm text-slate-600">You do not receive a stipend.</p> : (
              <>
                <Pill tone={d.status === "paid" ? "green" : "blue"}>{label(d.status)}</Pill>
                {d.period && <p className="mt-1 text-sm">Period: {d.period}</p>}
                {d.expected_on && <p className="text-sm">Expected on: <b>{date(d.expected_on)}</b></p>}
                <AsAt at={tool.as_at} source="Stipend payments" stale={tool.stale} />
              </>
            )}
          </Card>
        )}
      </Wrap>
    </Page>
  );
}

/** S-08: registration status, key dates and exam timetable. */
export function RegistrationPage() {
  const t = useT();
  const q = useTool<Registration>("/me/registration");
  return (
    <Page title={t("registration")} back>
      <Wrap q={q}>
        {(d, tool) => (
          <>
            <Card>
              <Pill tone={d.status === "registered" ? "green" : "amber"}>{label(d.status)}</Pill>
              <p className="mt-2 font-semibold">{d.programme}</p>
              <p className="text-sm text-slate-600">{d.campus} · {d.level}</p>
              <AsAt at={tool.as_at} source="Student information system" stale={tool.stale} onRefresh={() => q.refetch()} />
            </Card>
            <Card title="Key dates">
              <ul className="divide-y divide-slate-100 text-sm">
                {d.key_dates.map(([n, when]) => <li key={n} className="flex py-2"><span className="flex-1">{n}</span><b>{date(when)}</b></li>)}
              </ul>
            </Card>
            <Card title="Exams">
              <ul className="divide-y divide-slate-100 text-sm">
                {d.exams.map(([n, when, venue]) => <li key={n} className="py-2"><div className="font-medium">{n}</div><div className="text-slate-600">{date(when)} {time(when)} · {venue}</div></li>)}
              </ul>
            </Card>
          </>
        )}
      </Wrap>
    </Page>
  );
}
