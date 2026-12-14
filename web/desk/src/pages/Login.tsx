import { useQuery } from "@tanstack/react-query";
import { Headset } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { Button, ErrorNote, Spinner } from "../components/ui";
import { api, session } from "../lib/api";

type DevUsers = { staff: { username: string; display_name: string; roles: string[] }[] };

/** Local sign-in. In deployed environments this page is replaced by the Keycloak login (OIDC with MFA). */
export function Login() {
  const nav = useNavigate();
  const users = useQuery({ queryKey: ["dev-users"], queryFn: () => api<DevUsers>("/dev/users") });
  const [error, setError] = useState<unknown>(null);
  const [mfa, setMfa] = useState(true);
  // Everyone with a staff screen: the service desk, appointment counter, document office, communications and surveys.
  const deskRoles = ["agent", "supervisor", "administrator", "knowledge_manager", "appointment_officer", "document_officer", "communications_officer"];

  async function signIn(username: string) {
    setError(null);
    try {
      const r = await api<{ access_token: string; principal: { id: string; name: string; roles: string[]; kind: string } }>(
        "/dev/login", { method: "POST", body: { username, mfa } });
      session.set(r.access_token, r.principal);
      nav("/");
    } catch (e) {
      setError(e);
    }
  }

  return (
    <div className="flex min-h-full items-center justify-center bg-slate-100 p-6">
      <div className="w-full max-w-lg rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-1 flex items-center gap-2 text-lg font-semibold"><Headset className="size-5" aria-hidden /> Campus Concierge service desk</div>
        <p className="mb-4 text-sm text-slate-600">
          Local development sign-in. Choose a seeded staff member. In production, staff sign in through the College identity provider with multi-factor authentication.
        </p>
        <label className="mb-3 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={mfa} onChange={(e) => setMfa(e.target.checked)} />
          Signed in with multi-factor authentication (needed for the student context card)
        </label>
        {users.isLoading && <Spinner />}
        {users.error && <ErrorNote error={users.error} onRetry={() => users.refetch()} />}
        {error ? <ErrorNote error={error} /> : null}
        <ul className="divide-y divide-slate-100">
          {users.data?.staff.filter((s) => s.roles.some((r) => deskRoles.includes(r))).map((s) => (
            <li key={s.username} className="flex items-center justify-between py-2">
              <div>
                <div className="text-sm font-medium">{s.display_name}</div>
                <div className="text-xs text-slate-500">{s.username} · {s.roles.join(", ")}</div>
              </div>
              <Button size="sm" onClick={() => signIn(s.username)}>Sign in</Button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
