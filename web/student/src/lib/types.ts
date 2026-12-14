export type Tool<T> = { outcome: "ok" | "cache" | "unavailable"; data: T | null; as_at: string | null; stale?: boolean; message?: string };

export type Session = { starts_at: string; ends_at: string; subject: string; venue: string; lecturer: string; changed: boolean; change_note: string | null };
export type Timetable = { sessions: Session[] };
export type Results = { periods: { period: string; subjects: { subject: string; mark: number; outcome: string; components: [string, number][] }[] }[] };
export type Fees = { balance: string; due_date: string | null; due_amount: string; payment_reference: string; last_payments: { paid_on: string; amount: string; reference: string }[] };
export type Funding = { funder: string; status: string; outstanding_documents: string[] };
export type Stipend = { status: string; period?: string; expected_on?: string };
export type Registration = { status: string; programme: string; campus: string; level: string; key_dates: [string, string][]; exams: [string, string, string][] };
export type Summary = { timetable: Tool<Timetable>; fees: Tool<Fees>; funding: Tool<Funding>; stipend: Tool<Stipend>; registration: Tool<Registration> };

export type ChatMessage = {
  id: string; direction: "in" | "out"; sender_type: string; content_type: string; body: string | null; status: string; sent_at: string;
  channel: string | null; options: { id: string; title: string }[]; citations: { title: string; slug: string }[];
};

export type Ticket = { id: string; ref: string; subject: string; category: string; status: string; priority: string; created_at: string; updated_at: string; resolved_at: string | null; satisfaction: number | null };

export type Appointment = {
  id: string; service_id: string; service: string | null; starts_at: string; ends_at: string; status: string; venue: string | null; reason: string | null;
  checkin_code: string | null; can_change: boolean; change_cutoff: string; what_to_bring: string | null;
};
export type Service = { id: string; name: string; description: string | null; duration_min: number; venue: string | null; what_to_bring: string | null; cancel_cutoff_hours: number };
export type Slot = { slot: string; starts_at: string; ends_at: string; venue: string; remaining: number };

export type DocType = { id: string; code: string; name: string; description: string | null; fee: string; turnaround_hours: number; evidence_required: string[]; instant: boolean; eligible?: boolean; reasons?: string[] };
export type DocRequest = {
  id: string; ref: string; status: string; status_text: string; document_type: string | null; purpose: string | null; fee: string; payment_ref: string | null;
  decision_code: string | null; decision_reason: string | null; due_at: string | null; created_at: string; download: boolean; verification_code: string | null;
};

export type SurveyQ = { id: string; kind: "single" | "multi" | "scale" | "text"; prompt: string; required: boolean; options: { min?: number; max?: number; choices?: string[] } | null };
export type Survey = { id: string; title: string; kind: string; notice: string; questions: SurveyQ[]; invite_id?: string; case_kind?: string };
