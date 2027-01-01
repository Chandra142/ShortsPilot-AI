import { FormEvent, useEffect, useRef, useState } from "react";
import { MessageCircle, Send, Sparkles, X } from "lucide-react";
import { Badge, Button, Input } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

interface Message {
  role: "user" | "assistant";
  content: string;
  source?: "gemini" | "guide";
}

const STARTERS = [
  "How do I connect YouTube?",
  "Do you support English & Hindi?",
  "How does daily scheduling work?",
];

export function ChatAssistant() {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<Message[]>([
    {
      role: "assistant",
      content: "Hi! Ask me anything about ShortsPilot AI — setup, Hindi & English videos, YouTube OAuth, scheduling, or general questions.",
      source: "guide",
    },
  ]);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (open) {
      endRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, open]);

  async function sendText(rawText: string) {
    const text = rawText.trim();
    if (!text || loading) return;
    const history = messages.slice(-6).map((m) => ({ role: m.role, content: m.content }));
    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setInput("");
    setLoading(true);
    try {
      const res = await apiFetch<{ reply: string; source: "gemini" | "guide" }>("/api/assistant/chat", {
        method: "POST",
        body: JSON.stringify({ message: text, history }),
      });
      setMessages((prev) => [...prev, { role: "assistant", content: res.reply, source: res.source }]);
    } catch (err: any) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: err?.message || "Sorry, I couldn't respond right now. Please try again.",
          source: "guide",
        },
      ]);
    } finally {
      setLoading(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void sendText(input);
  }

  return (
    <div className="fixed bottom-5 right-5 z-50 flex flex-col items-end gap-3">
      {open && (
        <div
          role="dialog"
          aria-label="ShortsPilot AI assistant"
          className="flex h-[440px] w-[340px] max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-xl border border-border bg-card text-card-foreground shadow-xl"
        >
          <div className="flex items-center justify-between border-b border-border bg-muted/40 px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary text-primary-foreground">
                <Sparkles className="h-3.5 w-3.5" />
              </span>
              <div>
                <div className="text-sm font-semibold leading-none">Ask ShortsPilot</div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">Help &amp; Q&amp;A assistant</div>
              </div>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label="Close chat assistant"
              onClick={() => setOpen(false)}
            >
              <X className="h-4 w-4" />
            </Button>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto px-3 py-3 text-xs leading-relaxed">
            {messages.map((m, i) => (
              <div
                key={i}
                className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}
              >
                <div
                  className={`max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2 ${
                    m.role === "user"
                      ? "bg-primary text-primary-foreground"
                      : "border border-border bg-muted/50 text-foreground"
                  }`}
                >
                  {m.content}
                </div>
                {m.role === "assistant" && m.source && (
                  <span className="mt-1 px-1 text-[10px] text-muted-foreground">
                    {m.source === "gemini" ? "Gemini AI" : "Built-in guide"}
                  </span>
                )}
              </div>
            ))}
            {messages.length === 1 && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {STARTERS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => void sendText(q)}
                    className="rounded-full border border-border bg-background px-2.5 py-1 text-[11px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
                  >
                    {q}
                  </button>
                ))}
              </div>
            )}
            {loading && (
              <div className="flex items-start">
                <Badge variant="neutral">Thinking...</Badge>
              </div>
            )}
            <div ref={endRef} />
          </div>

          <form onSubmit={handleSubmit} className="flex items-center gap-2 border-t border-border bg-background p-2.5">
            <Input
              aria-label="Ask a question"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask any question..."
              maxLength={1000}
              disabled={loading}
              className="h-9 text-xs"
            />
            <Button type="submit" size="icon" aria-label="Send message" disabled={loading || !input.trim()}>
              <Send className="h-3.5 w-3.5" />
            </Button>
          </form>
        </div>
      )}

      <Button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={open ? "Minimize chat assistant" : "Open chat assistant"}
        className="h-12 rounded-full px-4 shadow-lg"
      >
        {open ? <X className="h-4 w-4" /> : <MessageCircle className="h-4 w-4" />}
        <span className="text-sm font-medium">{open ? "Close" : "Ask AI"}</span>
      </Button>
    </div>
  );
}
