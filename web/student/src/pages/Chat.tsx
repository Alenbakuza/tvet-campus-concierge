import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { BookOpen, Headset, Send, ThumbsDown, ThumbsUp } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { ErrorNote, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { time } from "../lib/format";
import { useT } from "../lib/i18n";
import type { ChatMessage } from "../lib/types";

type Conv = { conversation: { id: string; state: string; ticket_id: string | null }; messages: ChatMessage[] };

/** S-01: the same bot and the same handover as WhatsApp, one history across channels (FR-CC-CV-03). */
export function Chat() {
  const t = useT();
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const [rated, setRated] = useState<Record<string, boolean>>({});
  const end = useRef<HTMLDivElement>(null);
  // Live updates come by SSE (Shell); polling every 5 seconds covers proxies that block event streams.
  const q = useQuery({ queryKey: ["chat"], queryFn: () => api<Conv>("/me/conversations/current"), refetchInterval: 5000 });
  const send = useMutation({
    mutationFn: (b: { text?: string; reply_id?: string }) => api("/me/conversations/current/messages", { method: "POST", body: b }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["chat"] }),
  });
  const handover = useMutation({
    mutationFn: () => api("/me/conversations/current/handover", { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["chat"] }),
  });
  const feedback = useMutation({
    mutationFn: ({ id, helpful }: { id: string; helpful: boolean }) => api(`/messages/${id}/feedback`, { method: "POST", body: { helpful } }),
    onSuccess: (_, v) => setRated((r) => ({ ...r, [v.id]: v.helpful })),
  });
  const count = q.data?.messages.length ?? 0;
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [count]);

  const msgs = q.data?.messages ?? [];
  const lastOut = [...msgs].reverse().find((m) => m.direction === "out");
  const withAgent = q.data && ["waiting_agent", "with_agent"].includes(q.data.conversation.state);

  return (
    <div className="mx-auto flex h-[calc(100dvh-7.5rem)] max-w-2xl flex-col lg:h-[calc(100dvh-3.5rem)] lg:max-w-4xl lg:border-x lg:border-slate-200">
      <div className="flex items-center gap-2 border-b border-slate-200 bg-white px-4 py-2">
        <h1 className="flex-1 font-semibold">{t("chat")}</h1>
        {withAgent ? <span className="text-sm text-emerald-700">Connected to the help desk</span> : (
          <button className="inline-flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm font-medium text-brand-700 hover:bg-brand-50" onClick={() => handover.mutate()} disabled={handover.isPending}>
            <Headset className="size-4" aria-hidden /> {t("talkToSomeone")}
          </button>
        )}
      </div>
      <div className="flex-1 space-y-3 overflow-y-auto p-4" aria-live="polite">
        {q.isPending && <Spinner />}
        {q.error && <ErrorNote error={q.error} onRetry={() => q.refetch()} />}
        {msgs.length === 0 && !q.isPending && <p className="mt-10 text-center text-sm text-slate-500">Ask about your fees, timetable, results, funding or anything else.</p>}
        {msgs.map((m) => (
          <div key={m.id} className={clsx("flex", m.direction === "in" ? "justify-end" : "justify-start")}>
            <div className={clsx("max-w-[85%] rounded-2xl lg:max-w-[70%] px-3.5 py-2 text-[15px] shadow-sm", m.direction === "in" ? "rounded-br-sm bg-brand-600 text-white" : "rounded-bl-sm bg-white ring-1 ring-slate-200")}>
              {m.direction === "out" && m.sender_type === "agent" && <div className="mb-0.5 text-xs font-semibold text-emerald-700">Help desk</div>}
              <p className="whitespace-pre-line break-words">{m.body ?? "[attachment]"}</p>
              {m.citations.length > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {m.citations.map((c) => <Link key={c.slug} to={`/help/${c.slug}`} className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700"><BookOpen className="size-3" aria-hidden />{c.title}</Link>)}
                </div>
              )}
              <div className={clsx("mt-0.5 flex items-center gap-2 text-[11px]", m.direction === "in" ? "justify-end text-brand-100" : "text-slate-400")}>
                {m.channel && m.channel !== "pwa" && <span>via {m.channel === "whatsapp" ? "WhatsApp" : m.channel.toUpperCase()}</span>}
                {time(m.sent_at)}
                {m.direction === "out" && m.sender_type === "bot" && m.citations.length > 0 && (
                  rated[m.id] === undefined ? (
                    <span className="ml-auto flex gap-1">
                      <button className="rounded p-1.5 hover:bg-slate-100" aria-label={t("helpful")} onClick={() => feedback.mutate({ id: m.id, helpful: true })}><ThumbsUp className="size-3.5" aria-hidden /></button>
                      <button className="rounded p-1.5 hover:bg-slate-100" aria-label={t("notHelpful")} onClick={() => feedback.mutate({ id: m.id, helpful: false })}><ThumbsDown className="size-3.5" aria-hidden /></button>
                    </span>
                  ) : <span className="ml-auto">Thanks</span>
                )}
              </div>
            </div>
          </div>
        ))}
        {lastOut && lastOut.options.length > 0 && (
          <div className="flex flex-wrap justify-start gap-2">
            {lastOut.options.map((o) => (
              <button key={o.id} className="min-h-11 rounded-full border border-brand-600 bg-white px-3 text-sm font-medium text-brand-700 hover:bg-brand-50"
                onClick={() => send.mutate({ reply_id: o.id, text: o.title })}>{o.title}</button>
            ))}
          </div>
        )}
        <div ref={end} />
      </div>
      {send.error && <div className="px-4"><ErrorNote error={send.error} /></div>}
      <form className="flex items-end gap-2 border-t border-slate-200 bg-white p-3"
        onSubmit={(e) => { e.preventDefault(); if (text.trim()) { send.mutate({ text }); setText(""); } }}>
        <textarea className="max-h-32 min-h-11 flex-1 resize-none rounded-2xl border border-slate-300 px-3 py-2.5 text-base focus:border-brand-600 focus:outline-none"
          rows={1} maxLength={1000} placeholder={t("typeMessage")} aria-label={t("typeMessage")} value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} />
        <button type="submit" className="flex size-11 items-center justify-center rounded-full bg-brand-600 text-white disabled:opacity-50" disabled={!text.trim() || send.isPending} aria-label={t("send")}>
          <Send className="size-5" aria-hidden />
        </button>
      </form>
    </div>
  );
}
