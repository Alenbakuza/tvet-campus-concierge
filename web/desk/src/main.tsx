import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router";
import { HomeRedirect, Layout } from "./components/Layout";
import "./index.css";
import { ApiError } from "./lib/api";
import { AppointmentsPage } from "./pages/Appointments";
import { BroadcastsPage } from "./pages/Broadcasts";
import { CannedPage } from "./pages/Canned";
import { DocumentsPage } from "./pages/Documents";
import { SurveysPage } from "./pages/Surveys";
import { Inbox } from "./pages/Inbox";
import { Login } from "./pages/Login";
import { Routing } from "./pages/Routing";
import { Simulator } from "./pages/Simulator";
import { Ticket } from "./pages/Ticket";
import { Wallboard } from "./pages/Wallboard";

const client = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: true,
      // Do not retry client errors (403, 404, 412): only network and server failures.
      retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route element={<Layout />}>
            <Route index element={<HomeRedirect><Inbox /></HomeRedirect>} />
            <Route path="tickets/:id" element={<Ticket />} />
            <Route path="wallboard" element={<Wallboard />} />
            <Route path="routing" element={<Routing />} />
            <Route path="canned" element={<CannedPage />} />
            <Route path="simulator" element={<Simulator />} />
            <Route path="appointments" element={<AppointmentsPage />} />
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="broadcasts" element={<BroadcastsPage />} />
            <Route path="surveys" element={<SurveysPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
