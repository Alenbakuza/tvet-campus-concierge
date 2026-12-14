export type Sla = {
  first_response: null | { due: string; met?: boolean; done_at?: string; paused?: boolean; minutes_left?: number | null; breached?: boolean };
  resolution: null | { due: string; met?: boolean; done_at?: string; paused?: boolean; minutes_left?: number | null; breached?: boolean };
  paused: boolean;
};

export type TicketRow = {
  id: string;
  ref: string;
  subject: string;
  category: string;
  subcategory: string | null;
  priority: "low" | "normal" | "high" | "urgent";
  status: string;
  source: string;
  queue_id: string;
  queue: string | null;
  assignee_id: string | null;
  assignee: string | null;
  student_id: string | null;
  student?: string | null;
  conversation_id: string | null;
  language: string | null;
  welfare: boolean;
  created_at: string;
  updated_at: string;
  sla: Sla;
  row_version: number;
  satisfaction: number | null;
};

export type TicketDetail = TicketRow & {
  summary: string | null;
  hold_reason: string | null;
  resolution_code: string | null;
  rating_comment: string | null;
  messages: { id: string; author_type: string; author: string | null; visibility: string; body: string; created_at: string; channel: string | null }[];
  events: { event: string; at: string; actor: string; before: Record<string, unknown> | null; after: Record<string, unknown> | null }[];
  links: { ticket_id: string; ref: string; kind: string }[];
  watchers: { id: string; name: string }[];
  watching: boolean;
  lock: { id: string; name: string } | null;
};

export type ConversationView = {
  id: string;
  channel: "whatsapp" | "sms" | "pwa" | "email";
  state: string;
  language: string | null;
  ticket_id: string | null;
  student_id: string | null;
  window_open: boolean;
  window_expires_at: string | null;
  messages: {
    id: string;
    direction: "in" | "out";
    sender_type: string;
    sender: string | null;
    channel: string | null;
    content_type: string;
    status: string;
    sent_at: string;
    body: string | null;
    meta: { options?: { id: string; title: string }[]; citations?: { title: string; slug: string }[]; template_code?: string; fallback?: string };
  }[];
};

export type QueueMetrics = {
  id: string;
  name: string;
  waiting: number;
  open: number;
  oldest_wait_minutes: number;
  at_risk: number;
  breached: number;
  urgent: number;
  welfare: number;
  agents: Record<"online" | "busy" | "away" | "offline", number>;
  open_now: boolean;
};

export type Me = { id: string; name: string; roles: string[]; mfa: boolean; presence: string; queues: { id: string; name: string }[] };
