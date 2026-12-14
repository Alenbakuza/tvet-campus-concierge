import "./index.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, useCallback, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router";
import { useRegisterSW } from "virtual:pwa-register/react";
import { Shell } from "./components/Shell";
import { ApiError, api, session } from "./lib/api";
import { type Lang, LangContext, useT } from "./lib/i18n";
import { BookingDetailPage, BookingsPage, BookPage } from "./pages/Bookings";
import { Chat } from "./pages/Chat";
import { DocumentsPage, NewDocumentPage } from "./pages/Documents";
import { Home } from "./pages/Home";
import { HelpArticlePage, MorePage, NoticesPage, ProfilePage, SurveysPage } from "./pages/More";
import { NewRequestPage, RequestDetailPage, RequestsPage } from "./pages/Requests";
import { SignIn } from "./pages/SignIn";
import { FeesPage, FundingPage, RegistrationPage, ResultsPage, TimetablePage } from "./pages/Status";
import { VerifyPage } from "./pages/Verify";

const qc = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      // Client errors are final; offline and server errors retry twice.
      retry: (n, e) => !(e instanceof ApiError && e.status >= 400 && e.status < 500) && n < 2,
      networkMode: "offlineFirst", // let the service worker answer from cache when offline
    },
    // Writes run even when offline: the pages queue them in the encrypted outbox or show an offline error themselves.
    mutations: { networkMode: "always" },
  },
});

const LANG_KEY = "concierge.student.lang";

function UpdatePrompt() {
  const t = useT();
  const { needRefresh: [needRefresh], updateServiceWorker } = useRegisterSW();
  if (!needRefresh) return null;
  return (
    <div className="fixed inset-x-4 bottom-20 z-20 mx-auto flex max-w-md items-center gap-3 rounded-2xl bg-slate-900 p-3 text-sm text-white shadow-lg" role="status">
      <span className="flex-1">{t("updateReady")}</span>
      <button className="rounded-lg bg-white px-3 py-2 font-semibold text-slate-900" onClick={() => updateServiceWorker(true)}>{t("updateNow")}</button>
    </div>
  );
}

function App() {
  const [lang, setLangState] = useState<Lang>(() => {
    try {
      return (localStorage.getItem(LANG_KEY) as Lang) || (navigator.language.startsWith("zu") ? "zu" : "en");
    } catch {
      return "en";
    }
  });
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try { localStorage.setItem(LANG_KEY, l); } catch { /* ignore */ }
  }, []);
  // The saved preference wins once signed in (it also decides the language of WhatsApp and SMS messages).
  const [signedIn, setSignedIn] = useState(!!session.get());
  useEffect(() => session.subscribe(() => setSignedIn(!!session.get())), []);
  useEffect(() => {
    if (!signedIn) return;
    api<{ language: Lang }>("/me/preferences").then((p) => setLang(p.language)).catch(() => undefined);
  }, [signedIn, setLang]);
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);
  const ctx = useMemo(() => ({ lang, setLang }), [lang, setLang]);

  return (
    <LangContext.Provider value={ctx}>
      <BrowserRouter>
        <Routes>
          <Route path="/sign-in" element={<SignIn />} />
          <Route path="/verify" element={<VerifyPage />} />
          <Route path="/verify/:code" element={<VerifyPage />} />
          <Route element={<Shell />}>
            <Route index element={<Home />} />
            <Route path="chat" element={<Chat />} />
            <Route path="help/:slug" element={<HelpArticlePage />} />
            <Route path="requests" element={<RequestsPage />} />
            <Route path="requests/new" element={<NewRequestPage />} />
            <Route path="requests/:id" element={<RequestDetailPage />} />
            <Route path="bookings" element={<BookingsPage />} />
            <Route path="bookings/new" element={<BookPage />} />
            <Route path="bookings/:id" element={<BookingDetailPage />} />
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="documents/new" element={<NewDocumentPage />} />
            <Route path="status/timetable" element={<TimetablePage />} />
            <Route path="status/results" element={<ResultsPage />} />
            <Route path="status/fees" element={<FeesPage />} />
            <Route path="status/funding" element={<FundingPage />} />
            <Route path="status/registration" element={<RegistrationPage />} />
            <Route path="notices" element={<NoticesPage />} />
            <Route path="surveys" element={<SurveysPage />} />
            <Route path="profile" element={<ProfilePage />} />
            <Route path="more" element={<MorePage />} />
            <Route path="*" element={<Home />} />
          </Route>
        </Routes>
      </BrowserRouter>
      <UpdatePrompt />
    </LangContext.Provider>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
