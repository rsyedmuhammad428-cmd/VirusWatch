/**
 * Pure helpers for the AI assistant's request/response contract (`POST /ai/ask`).
 * Kept free of React and network code so they can be unit-tested.
 *
 * Every response field beyond answer/citations/limitations is optional: an older backend that
 * does not send them still renders correctly.
 */
import type { AiAnswer, AiAnswerMode, AiFact, AiFollowUp, AiHistoryTurn, Citation } from "./types";

export interface RawCitation {
  marker?: string;
  kind?: string;
  label: string;
  source_url?: string | null;
  retrieved_at?: string | null;
  publisher?: string | null;
  licence?: string | null;
  reporting_period?: string | null;
  data_status?: string | null;
  is_stale?: boolean | null;
  data_age_days?: number | null;
  excerpt?: string | null;
  api_path?: string | null;
  cited_in_answer?: boolean | null;
  quality_flags?: string[] | null;
}

export interface RawAskResponse {
  answer: string;
  citations?: RawCitation[];
  limitations?: string[];
  insufficient_evidence?: boolean;
  answer_mode?: AiAnswerMode | null;
  answer_label?: string | null;
  facts?: AiFact[];
  follow_ups?: AiFollowUp[];
  data_notes?: string[];
}

export const MAX_HISTORY_TURNS = 8;
export const MAX_TURN_CHARS = 2000;

/** Only http(s) links are ever rendered as clickable (no javascript: or data: URLs). */
export function safeUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}

export function mapCitation(c: RawCitation): Citation {
  const notes: string[] = [];
  if (c.data_age_days != null && c.is_stale) notes.push(`period ended ${c.data_age_days} days ago`);
  if (c.quality_flags?.length) notes.push(`quality flags: ${c.quality_flags.join(", ")}`);
  return {
    title: c.label,
    url: safeUrl(c.source_url),
    organization: c.publisher ?? null,
    reporting_period: c.reporting_period ?? null,
    data_freshness: c.retrieved_at ?? null,
    limitations: notes.length ? notes.join("; ") : null,
    marker: c.marker ?? null,
    kind: c.kind ?? null,
    licence: c.licence ?? null,
    data_status: c.data_status ?? null,
    is_stale: c.is_stale ?? null,
    excerpt: c.excerpt ?? null,
    api_path: c.api_path ?? null,
    cited_in_answer: c.cited_in_answer ?? null,
  };
}

export function mapAskResponse(r: RawAskResponse): AiAnswer {
  return {
    answer: r.answer,
    evidence: {
      citations: (r.citations ?? []).map(mapCitation),
      limitations: r.limitations ?? [],
    },
    answer_mode: r.answer_mode ?? null,
    answer_label: r.answer_label ?? null,
    facts: r.facts ?? [],
    follow_ups: r.follow_ups ?? [],
    data_notes: r.data_notes ?? [],
    insufficient_evidence: r.insufficient_evidence ?? false,
  };
}

interface HistorySource {
  role: "user" | "assistant";
  content: string;
  error?: boolean;
  streaming?: boolean;
}

/**
 * The most recent completed turns, trimmed to the backend's limits. Failed and in-flight turns
 * are excluded so an error message is never fed back as context.
 */
export function buildHistory(messages: HistorySource[]): AiHistoryTurn[] {
  return messages
    .filter((m) => !m.error && !m.streaming && m.content.trim().length > 0)
    .slice(-MAX_HISTORY_TURNS)
    .map((m) => ({ role: m.role, content: m.content.trim().slice(0, MAX_TURN_CHARS) }));
}
