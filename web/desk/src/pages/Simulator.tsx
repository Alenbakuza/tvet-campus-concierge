import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { FileWarning, Image, Paperclip, PowerOff, Send, Smartphone } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button, inputCls } from "../components/ui";
import { api } from "../lib/api";
import { time } from "../lib/format";

type Out = { provider_message_id: string; at: string; channel: string; kind: string; text: string; buttons: [string, string][]; list_items: [string, string][]; template_code: string | null; template_params: string[] };
type Line = { side: "me" | "them"; at: string; text: string; channel: string; buttons?: [string, string][]; template?: string | null };

/**
 * Local phone simulator: sends correctly signed WhatsApp or SMS webhooks to the API and shows what the fake
 * provider delivered back. It exists only in local and test environments (the /dev routes are not mounted elsewhere).
 */
export function Simulator() {
  const qc = useQueryClient();
  const [number, setNumber] = useState("+27710000001");
  const [channel, setChannel] = useState<"whatsapp" | "sms">("whatsapp");
  const [text, setText] = useState("");
  const [mine, setMine] = useState<Line[]>([]);
  const end = useRef<HTMLDivElement>(null);
  const inbox = useQuery({ queryKey: ["sim-inbox", number], queryFn: () => api<{ items: Out[] }>("/dev/simulator/inbox", { query: { e164: number } }), refetchInterval: 2000 });
  const [down, setDown] = useState<string[]>([]);

  const send = useMutation({
    mutationFn: (b: { text?: string; reply_id?: string; reply_title?: string; media?: string }) =>
      api("/dev/simulator/send", { method: "POST", body: { channel, from_e164: number, text: b.text ?? "", ...b } }),
    onMutate: (b) => setMine((m) => [...m, { side: "me", at: new Date().toISOString(), text: b.reply_title ?? b.text ?? `[${b.media} attachment]`, channel }]),
    onSettled: () => { qc.invalidateQueries({ queryKey: ["sim-inbox", number] }); qc.invalidateQueries({ queryKey: ["tickets"] }); },
  });
  const outage = useMutation({
    mutationFn: (system: string) => api<{ down: string[] }>("/dev/simulator/outage", { method: "POST", body: { system, down: !down.includes(system) } }),
    onSuccess: (r) => setDown(r.down),
  });

  const lines: Line[] = [
    ...mine.filter((m) => m.channel === channel || true),
    ...(inbox.data?.items ?? []).map((o) => ({ side: "them" as const, at: o.at, text: o.text || (o.template_code ? `Template ${o.template_code}: ${o.template_params.join(", ")}` : ""), channel: o.channel, buttons: [...o.buttons, ...o.list_items], template: o.template_code })),
  ].sort((a, b) => a.at.localeCompare(b.at));
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [lines.length]);

  return (
    <div className="scroll-thin flex h-full flex-wrap gap-6 overflow-y-auto p-6">
      <div className="flex h-[640px] w-[360px] flex-col overflow-hidden rounded-[2rem] border-8 border-slate-800 bg-slate-100 shadow-xl">
        <div className="flex items-center gap-2 bg-emerald-700 px-3 py-2 text-white">
          <Smartphone className="size-4" aria-hidden /><span className="text-sm font-medium">College Concierge</span>
          <span className="ml-auto text-xs opacity-80">{channel === "whatsapp" ? "WhatsApp" : "SMS"}</span>
        </div>
        <div className="scroll-thin flex-1 space-y-2 overflow-y-auto p-3" aria-live="polite">
          {lines.length === 0 && <p className="mt-8 text-center text-sm text-slate-500">Say "hi" to start.</p>}
          {lines.map((l, i) => (
            <div key={i} className={clsx("flex", l.side === "me" ? "justify-end" : "justify-start")}>
              <div className={clsx("max-w-[85%] rounded-lg px-2.5 py-1.5 text-sm shadow-sm", l.side === "me" ? "bg-emerald-100" : "bg-white", l.channel === "sms" && "ring-1 ring-sky-300")}>
                {l.channel === "sms" && <div className="text-[10px] font-semibold text-sky-700">SMS</div>}
                <p className="whitespace-pre-line break-words">{l.text}</p>
                {l.buttons && l.buttons.length > 0 && (
                  <div className="mt-1.5 flex flex-col gap-1">
                    {l.buttons.map(([id, title]) => (
                      <button key={id} className="rounded border border-emerald-600 px-2 py-1 text-xs text-emerald-700 hover:bg-emerald-50"
                        onClick={() => send.mutate({ reply_id: id, reply_title: title })}>{title}</button>
                    ))}
                  </div>
                )}
                <div className="mt-0.5 text-right text-[10px] text-slate-400">{time(l.at)}</div>
              </div>
            </div>
          ))}
          <div ref={end} />
        </div>
        <form className="flex items-center gap-1 border-t border-slate-200 bg-white p-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { send.mutate({ text }); setText(""); } }}>
          <input className={inputCls} placeholder="Message" value={text} onChange={(e) => setText(e.target.value)} aria-label="Message" />
          <Button type="submit" size="sm" disabled={!text.trim()} aria-label="Send"><Send className="size-4" aria-hidden /></Button>
        </form>
      </div>

      <div className="max-w-md flex-1 space-y-4 text-sm">
        <h1 className="text-xl font-semibold">Phone simulator</h1>
        <p className="text-slate-600">Local testing only. Messages go through the real signed webhook, the bot and the outbound queue; replies come from the fake messaging provider. No real WhatsApp or SMS is sent.</p>
        <label className="block">Phone number
          <input className={inputCls} value={number} onChange={(e) => { setNumber(e.target.value); setMine([]); }} />
          <span className="text-xs text-slate-500">Seeded students use +277100000NN (NN = 01 to 20). Any other number is an unknown contact.</span>
        </label>
        <div className="flex gap-2">
          {(["whatsapp", "sms"] as const).map((c) => <Button key={c} size="sm" variant={channel === c ? "primary" : "secondary"} onClick={() => setChannel(c)}>{c === "whatsapp" ? "WhatsApp" : "SMS"}</Button>)}
        </div>
        <div>
          <div className="mb-1 font-medium">Send an attachment</div>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => send.mutate({ media: "png" })}><Image className="size-4" aria-hidden /> Photo</Button>
            <Button size="sm" variant="secondary" onClick={() => send.mutate({ media: "pdf" })}><Paperclip className="size-4" aria-hidden /> PDF</Button>
            <Button size="sm" variant="secondary" onClick={() => send.mutate({ media: "eicar" })}><FileWarning className="size-4" aria-hidden /> Infected test file</Button>
          </div>
        </div>
        <div>
          <div className="mb-1 font-medium">Simulate a College system outage</div>
          <div className="flex gap-2">
            {["sis", "finance", "funder"].map((s) => (
              <Button key={s} size="sm" variant={down.includes(s) ? "danger" : "secondary"} onClick={() => outage.mutate(s)}>
                <PowerOff className="size-4" aria-hidden /> {s.toUpperCase()} {down.includes(s) ? "down" : "up"}
              </Button>
            ))}
          </div>
        </div>
        <div className="rounded-md bg-slate-100 p-3 text-xs text-slate-600">
          Try: "hi", "what is my fee balance", "when does registration close", "I want to talk to a person", "STOP".
          The demo student is 2023 0001, born 2004/03/21; the linking code is shown in the phone's SMS.
        </div>
        {send.error && <p className="text-red-700">{(send.error as Error).message}</p>}
      </div>
    </div>
  );
}
