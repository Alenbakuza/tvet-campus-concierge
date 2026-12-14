import { KeyRound } from "lucide-react";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { Button, ErrorNote, Field, inputCls } from "../components/ui";
import { api, ApiError, session } from "../lib/api";
import { useLang, useT } from "../lib/i18n";

type Challenge = { challenge_id: string; sent_to: string; expires_in_seconds: number };
type Tokens = { access_token: string; refresh_token: string; expires_in: number };

/** S-02: passwordless sign-in with a one-time code to the registered number (ADR-CC-05, section 10.2). */
export function SignIn() {
  const t = useT();
  const { lang, setLang } = useLang();
  const nav = useNavigate();
  const loc = useLocation();
  const [number, setNumber] = useState("");
  const [dob, setDob] = useState("");
  const [challenge, setChallenge] = useState<Challenge | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [devCode, setDevCode] = useState<string | null>(null);

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setChallenge(await api<Challenge>("/identity/challenges", { method: "POST", body: { student_number: number.trim(), date_of_birth: dob } }));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    if (!challenge) return;
    setBusy(true);
    setError(null);
    try {
      const tokens = await api<Tokens>(`/identity/challenges/${challenge.challenge_id}/verify`, { method: "POST", body: { code: code.trim() } });
      session.set(tokens);
      nav((loc.state as { from?: string } | null)?.from ?? "/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError && err.code === "OTP_INVALID" ? new Error(t("wrongDetails")) : err);
    } finally {
      setBusy(false);
    }
  }

  async function showDevCode() {
    try {
      setDevCode((await api<{ code: string }>("/dev/simulator/otp", { query: { student_number: number.trim() } })).code);
    } catch {
      setDevCode("not found");
    }
  }

  return (
    <div className="flex min-h-full">
    {/* On a computer, a brand panel sits beside the form; on a phone only the form shows. */}
    <aside className="hidden w-[45%] flex-col justify-between bg-brand-700 p-12 text-white lg:flex">
      <div className="flex items-center gap-3 text-xl font-bold"><img src="/icon.svg" alt="" className="size-10 rounded-lg bg-white p-1" />{t("appName")}</div>
      <div className="space-y-6">
        <h2 className="text-4xl leading-tight font-bold">Your College help desk, on any device.</h2>
        <ul className="space-y-3 text-lg text-brand-100">
          <li>Fees, funding, timetable and results, with the time each was last updated</li>
          <li>Ask a question or talk to a person, the same as on WhatsApp</li>
          <li>Book appointments and request documents</li>
        </ul>
      </div>
      <p className="text-sm text-brand-200">Also available on WhatsApp and SMS. Install this app from your browser menu to use it offline.</p>
    </aside>
    <div className="mx-auto flex min-h-full w-full max-w-md flex-col justify-center px-6 py-10">
      <div className="mb-6 flex items-center gap-3">
        <img src="/icon.svg" alt="" className="size-12" />
        <div>
          <h1 className="text-2xl font-bold">{t("appName")}</h1>
          <p className="text-sm text-slate-600">{t("signIn")}</p>
        </div>
        <select className="ml-auto rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm" value={lang} onChange={(e) => setLang(e.target.value as "en" | "zu")} aria-label={t("language")}>
          <option value="en">English</option>
          <option value="zu">isiZulu</option>
        </select>
      </div>
      {!challenge ? (
        <form onSubmit={start} className="space-y-4">
          <p className="text-sm text-slate-600">{t("signInIntro")}</p>
          <Field label={t("studentNumber")}>
            <input className={inputCls} inputMode="numeric" autoComplete="username" required pattern="\d{8,10}" value={number} onChange={(e) => setNumber(e.target.value)} />
          </Field>
          <Field label={t("dateOfBirth")}>
            <input className={inputCls} type="date" required autoComplete="bday" value={dob} onChange={(e) => setDob(e.target.value)} />
          </Field>
          {error ? <ErrorNote error={error} /> : null}
          <Button type="submit" className="w-full" disabled={busy}>{t("sendCode")}</Button>
        </form>
      ) : (
        <form onSubmit={verify} className="space-y-4">
          <p className="text-sm text-slate-700">{t("codeSent", { n: challenge.sent_to.replace(/\D/g, "") })}</p>
          <Field label={t("enterCode")}>
            {/* Paste is allowed and the field accepts the platform's one-time-code autofill (WCAG 3.3.8). */}
            <input className={`${inputCls} text-center text-2xl tracking-[0.5em]`} inputMode="numeric" autoComplete="one-time-code" required
              maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} autoFocus />
          </Field>
          {error ? <ErrorNote error={error} /> : null}
          <Button type="submit" className="w-full" disabled={busy || code.length !== 6}><KeyRound className="size-4" aria-hidden /> {t("verify")}</Button>
          <button type="button" className="w-full text-sm text-brand-700 underline" onClick={() => { setChallenge(null); setCode(""); }}>{t("cancel")}</button>
          {import.meta.env.DEV && (
            <p className="rounded bg-slate-100 p-2 text-xs text-slate-600">
              Local testing: the SMS goes to the fake provider.{" "}
              <button type="button" className="underline" onClick={showDevCode}>Show the code</button>
              {devCode && <b className="ml-1">{devCode}</b>}
            </p>
          )}
        </form>
      )}
    </div>
    </div>
  );
}
