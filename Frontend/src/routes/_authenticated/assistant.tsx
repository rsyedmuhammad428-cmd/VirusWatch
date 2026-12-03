import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import {
  Bot,
  Check,
  Copy,
  ExternalLink,
  Loader2,
  Send,
  Square,
  ThumbsDown,
  ThumbsUp,
  UserRound,
} from "lucide-react";

import { AppLayout } from "@/components/app-layout";
import { ChartAnswerCard } from "@/components/chart-answer";
import { BackendStateCard } from "@/components/data-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { useBackendQuery, useBackendStatus } from "@/lib/api/hooks";
import { api } from "@/lib/api/endpoints";
import { formatDate } from "@/lib/format";
import { buildHistory, safeUrl } from "@/lib/api/aiMapping";
import type { AiAnswerMode, AiFact, AiFollowUp, ChartAnswer, Citation } from "@/lib/api/types";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/_authenticated/assistant")({
  head: () => ({
    meta: [
      { title: "AI Research Assistant — VirusWatch" },
      { name: "description", content: "Evidence-based answers with citations to approved surveillance records and reference documents." },
      { property: "og:title", content: "AI Research Assistant — VirusWatch" },
      { property: "og:description", content: "Evidence-based answers with citations to approved surveillance records and reference documents." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: AssistantPage,
});

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  limitations?: string[];
  validatedAnalysis?: string | null;
  answerMode?: AiAnswerMode | null;
  answerLabel?: string | null;
  facts?: AiFact[];
  followUps?: AiFollowUp[];
  dataNotes?: string[];
  error?: boolean;
  /** True while answer text is still streaming in from the backend. */
  streaming?: boolean;
  /** AI Chart Intelligence answer (chart mode). */
  chart?: ChartAnswer | null;
}

const SUGGESTED_QUESTIONS = [
  "What does the latest available influenza surveillance report indicate?",
  "How has the most recent indicator changed over the available reporting periods?",
  "What official guidance applies to this disease?",
  "How do the available Pakistan and US datasets differ?",
  "Which sources support this explanation?",
  "What limitations should be considered before interpreting this trend?",
];

function AssistantPage() {
  const { status, baseUrl, recheck } = useBackendStatus();
  const ready = status === "ready";

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"answer" | "chart">("answer");
  const scrollRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, busy]);

  function stop() {
    abortRef.current?.abort();
  }

  async function ask(question: string, followUp?: AiFollowUp) {
    const trimmed = question.trim();
    if (!trimmed || busy) return;
    // Context for follow-ups: the completed turns before this one (never errors or partial text).
    const history = buildHistory(messages);
    setInput("");
    setBusy(true);
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: "user", content: trimmed };
    const assistantId = `a-${Date.now()}`;
    const placeholder: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      streaming: true,
    };
    setMessages((prev) => [...prev, userMsg, placeholder]);

    const controller = new AbortController();
    abortRef.current = controller;

    const update = (fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((prev) => prev.map((m) => (m.id === assistantId ? fn(m) : m)));

    try {
      if (mode === "chart" && !followUp) {
        const chart = await api.askChart(trimmed, controller.signal);
        update((m) => ({
          ...m,
          content: "",
          chart,
          streaming: false,
          error: false,
        }));
        return;
      }
      const answer = await api.askAi(trimmed, controller.signal, {
        history,
        country_code: followUp?.country_code ?? null,
        disease: followUp?.disease ?? null,
      });
      update((m) => ({
        ...m,
        content: answer.answer,
        citations: answer.evidence?.citations ?? [],
        limitations: answer.evidence?.limitations ?? [],
        validatedAnalysis: answer.validated_analysis ?? null,
        answerMode: answer.answer_mode ?? null,
        answerLabel: answer.answer_label ?? null,
        facts: answer.facts ?? [],
        followUps: answer.follow_ups ?? [],
        dataNotes: answer.data_notes ?? [],
        streaming: false,
        error: false,
      }));
    } catch (requestError) {
      if (controller.signal.aborted) {
        update((m) => ({ ...m, streaming: false }));
        toast.info("Response stopped");
      } else {
        update((m) => ({
          ...m,
          streaming: false,
          error: true,
          content:
            requestError instanceof Error
              ? `The assistant could not answer: ${requestError.message}`
              : "The assistant could not answer this question.",
        }));
      }
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  return (
    <AppLayout>
      <div className="space-y-5">
        <BackendStateCard status={status} baseUrl={baseUrl} onRetry={recheck} />

        <Card className="flex h-[calc(100vh-13rem)] min-h-[520px] flex-col">
          {/* Conversation */}
          <div ref={scrollRef} className="flex-1 space-y-5 overflow-y-auto p-5">
            {messages.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center gap-4 text-center">
                <span className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary">
                  <Bot className="size-6" />
                </span>
                <div className="max-w-md space-y-1.5">
                  <h2 className="font-display text-lg font-semibold text-foreground">
                    Ask the research assistant
                  </h2>
                  <p className="text-sm text-muted-foreground">
                    Answers come from the surveillance backend and include retrieved evidence
                    and citations when available. If the database has no supporting records,
                    the assistant will say so instead of inventing an answer.
                  </p>
                </div>
                {ready ? (
                  <div className="flex max-w-xl flex-wrap justify-center gap-2">
                    {SUGGESTED_QUESTIONS.map((q) => (
                      <button
                        key={q}
                        type="button"
                        onClick={() => ask(q)}
                        className="rounded-full border border-border bg-background px-3 py-1.5 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : (
              messages.map((msg) =>
                msg.role === "user" ? (
                  <div key={msg.id} className="flex justify-end gap-3">
                    <div className="max-w-[75%] rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-sm text-primary-foreground">
                      {msg.content}
                    </div>
                    <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-secondary text-secondary-foreground">
                      <UserRound className="size-4" />
                    </span>
                  </div>
                ) : (
                  <AssistantMessage key={msg.id} message={msg} onFollowUp={(f) => ask(f.question, f)} disabled={busy} />
                ),
              )
            )}
          </div>

          {/* Composer */}
          <div className="border-t border-border p-3">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                ask(input);
              }}
              className="flex gap-2"
            >
              <div role="group" aria-label="Answer type" className="flex shrink-0 rounded-md border border-border p-0.5">
                {(["answer", "chart"] as const).map((m) => (
                  <Button
                    key={m}
                    type="button"
                    size="sm"
                    variant={mode === m ? "secondary" : "ghost"}
                    aria-pressed={mode === m}
                    onClick={() => setMode(m)}
                    className="h-8 px-2.5"
                  >
                    {m === "answer" ? "Answer" : "Chart"}
                  </Button>
                ))}
              </div>
              <Input
                placeholder={
                  !ready
                    ? "Connect the surveillance backend first"
                    : mode === "chart"
                      ? "e.g. Compare influenza positivity in Pakistan vs the United States, last 26 weeks"
                      : "Ask about surveillance data, guidance or limitations…"
                }
                value={input}
                onChange={(e) => setInput(e.target.value)}
                disabled={!ready || busy}
              />
              {busy ? (
                <Button
                  type="button"
                  size="icon"
                  variant="outline"
                  onClick={stop}
                  aria-label="Stop response"
                  title="Stop the live response"
                >
                  <Square className="size-4" />
                </Button>
              ) : (
                <Button type="submit" size="icon" disabled={!ready || !input.trim()} aria-label="Send question">
                  <Send />
                </Button>
              )}
            </form>
          </div>
        </Card>
      </div>
    </AppLayout>
  );
}

const MODE_BADGES: Partial<Record<AiAnswerMode, string>> = {
  verified_generation: "Checked against sources",
  data_only: "Data only (no AI text)",
  insufficient_evidence: "No supporting data found",
  general_background: "General background, not VirusWatch data",
  official_guidance: "Official guidance, quoted (no AI text)",
};

const FACTS_PREVIEW = 6;

function FactsPanel({ facts }: { facts: AiFact[] }) {
  const [expanded, setExpanded] = useState(false);
  const groups: Array<{ kind: AiFact["kind"]; title: string }> = [
    { kind: "trend", title: "How it changed (computed by VirusWatch from the data below)" },
    { kind: "observed", title: "Observed data" },
    { kind: "statistical", title: "Statistical screening (not confirmed outbreaks)" },
  ];
  return (
    <div className="space-y-3">
      {groups.map(({ kind, title }) => {
        const all = facts.filter((f) => f.kind === kind);
        if (all.length === 0) return null;
        const collapsible = kind === "observed" && all.length > FACTS_PREVIEW;
        const items = collapsible && !expanded ? all.slice(-FACTS_PREVIEW) : all;
        return (
          <div key={kind} className="rounded-xl border border-border bg-card px-4 py-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-primary">
              {title}
              {collapsible ? ` (${all.length})` : ""}
            </p>
            <ul className="mt-2 space-y-2 text-sm">
              {items.map((f, i) => (
                <li key={`${f.marker}-${i}`}>
                  <span className="font-mono text-xs text-muted-foreground">{f.marker}</span> {f.text}
                  {f.caveats.map((c, j) => (
                    <p key={j} className="mt-0.5 text-xs text-muted-foreground">Note: {c}</p>
                  ))}
                </li>
              ))}
            </ul>
            {collapsible ? (
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                className="mt-2 text-xs font-medium text-primary underline-offset-4 hover:underline"
              >
                {expanded ? "Show the latest only" : `Show all ${all.length} data points`}
              </button>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

function AssistantMessage({
  message,
  onFollowUp,
  disabled,
}: {
  message: ChatMessage;
  onFollowUp?: (followUp: AiFollowUp) => void;
  disabled?: boolean;
}) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    await navigator.clipboard.writeText(message.content);
    setCopied(true);
    toast.success("Answer copied");
    setTimeout(() => setCopied(false), 2000);
  }

  if (message.chart) {
    return (
      <div className="flex gap-3">
        <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/15 text-primary">
          <Bot className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <ChartAnswerCard answer={message.chart} />
        </div>
      </div>
    );
  }

  if (message.error) {
    return (
      <div className="flex gap-3">
        <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-destructive/15 text-destructive">
          <Bot className="size-4" />
        </span>
        <p className="max-w-[75%] rounded-2xl rounded-bl-md border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-sm text-foreground">
          {message.content}
        </p>
      </div>
    );
  }

  const streamingText = message.streaming && !message.content;

  return (
    <div className="flex gap-3">
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/15 text-primary">
        <Bot className="size-4" />
      </span>
      <div className="max-w-[85%] space-y-3">
        {streamingText ? (
          <div className="flex items-center gap-2 rounded-2xl rounded-bl-md border border-border bg-card px-4 py-3 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin text-primary" />
            Consulting surveillance data…
          </div>
        ) : message.content ? (
          <>
          {message.facts && message.facts.length > 0 ? <FactsPanel facts={message.facts} /> : null}
          <div className="rounded-2xl rounded-bl-md border border-border bg-card px-4 py-3 text-sm leading-relaxed text-foreground">
            {message.answerLabel ? (
              <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {message.answerLabel}
              </p>
            ) : null}
            {/* Keep the answer's own paragraphs and bullet lines (no HTML is interpreted). */}
            <div className="whitespace-pre-line">{message.content}</div>
            {message.streaming ? (
              <span className="ml-0.5 inline-block h-4 w-[2px] translate-y-0.5 animate-pulse bg-primary align-middle" />
            ) : null}
            {message.validatedAnalysis ? (
              <div className="mt-3 rounded-lg border-l-2 border-primary bg-muted/50 px-3 py-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-primary">
                  Backend-validated analysis
                </p>
                <p className="mt-1 text-sm text-muted-foreground">{message.validatedAnalysis}</p>
              </div>
            ) : null}
          </div>
          </>
        ) : null}

        {message.answerMode && MODE_BADGES[message.answerMode] ? (
          <Badge variant="secondary" className="font-normal">{MODE_BADGES[message.answerMode]}</Badge>
        ) : null}

        {message.citations && message.citations.length > 0 ? (
          <Collapsible>
            <CollapsibleTrigger className="group inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-2.5 py-1 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground">
              <ExternalLink className="size-3.5" />
              {message.citations.length} source{message.citations.length > 1 ? "s" : ""}
              <span className="transition-transform group-data-[state=open]:rotate-180">▾</span>
            </CollapsibleTrigger>
            <CollapsibleContent className="mt-2 space-y-2">
              {message.citations.map((c, i) => (
                <div key={i} className="rounded-lg border border-border bg-background p-3 text-sm">
                  <p className="font-medium text-foreground">
                    {safeUrl(c.url) ? (
                      <a href={safeUrl(c.url) ?? undefined} target="_blank" rel="noreferrer noopener" className="text-primary underline-offset-4 hover:underline">
                        {c.title}
                      </a>
                    ) : (
                      c.title
                    )}
                  </p>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {[c.marker, c.organization, c.licence ? `Licence: ${c.licence}` : null, formatDate(c.publication_date), c.reporting_period, c.page ? `p. ${c.page}` : null, c.data_freshness]
                      .filter(Boolean)
                      .join(" · ") || "Source details pending"}
                  </p>
                  {c.excerpt ? (
                    <p className="mt-1 border-l-2 border-border pl-2 text-xs italic text-muted-foreground">
                      “{c.excerpt}”
                    </p>
                  ) : null}
                  {c.limitations ? (
                    <p className="mt-1 text-xs text-muted-foreground">Limitations: {c.limitations}</p>
                  ) : null}
                </div>
              ))}
            </CollapsibleContent>
          </Collapsible>
        ) : null}

        {message.limitations && message.limitations.length > 0 ? (
          <div className="space-y-1">
            {message.limitations.map((limitation, i) => (
              <Badge key={i} variant="outline" className="border-warning/40 bg-warning/10 font-normal text-warning-foreground">
                {limitation}
              </Badge>
            ))}
          </div>
        ) : null}

        {message.dataNotes && message.dataNotes.length > 0 ? (
          <ul className="space-y-0.5 text-xs text-muted-foreground">
            {message.dataNotes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        ) : null}

        {!message.streaming && message.followUps && message.followUps.length > 0 && onFollowUp ? (
          <div className="flex flex-wrap gap-2" aria-label="Suggested follow-up questions">
            {message.followUps.map((f) => (
              <button
                key={f.question}
                type="button"
                disabled={disabled}
                onClick={() => onFollowUp(f)}
                className="rounded-full border border-border bg-background px-3 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground disabled:opacity-50"
              >
                {f.label}
              </button>
            ))}
          </div>
        ) : null}

        {!message.streaming ? (
          <div className="flex items-center gap-1">
            <Button variant="ghost" size="icon" className="size-7 text-muted-foreground" onClick={copy} aria-label="Copy answer">
              {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="size-7 text-muted-foreground"
              disabled
              aria-label="Helpful"
              title="Feedback becomes available when the backend supports it"
            >
              <ThumbsUp className="size-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="size-7 text-muted-foreground"
              disabled
              aria-label="Not helpful"
              title="Feedback becomes available when the backend supports it"
            >
              <ThumbsDown className="size-3.5" />
            </Button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
