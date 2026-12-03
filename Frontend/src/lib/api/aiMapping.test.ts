import { describe, expect, it } from "vitest";
import { buildHistory, mapAskResponse, safeUrl } from "./aiMapping";

describe("safeUrl", () => {
  it("allows only http(s) links", () => {
    expect(safeUrl("https://www.who.int/x")).toBe("https://www.who.int/x");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl("data:text/html,hi")).toBeNull();
    expect(safeUrl("not a url")).toBeNull();
    expect(safeUrl(null)).toBeNull();
  });
});

describe("mapAskResponse", () => {
  it("still handles the original response shape (older backend)", () => {
    const out = mapAskResponse({
      answer: "ok",
      citations: [{ marker: "[S1]", kind: "structured", label: "WHO FluNet", source_url: "https://x.test", retrieved_at: null }],
      limitations: ["a"],
    });
    expect(out.answer).toBe("ok");
    expect(out.evidence?.citations[0]?.title).toBe("WHO FluNet");
    expect(out.evidence?.citations[0]?.url).toBe("https://x.test/");
    expect(out.facts).toEqual([]);
    expect(out.follow_ups).toEqual([]);
    expect(out.answer_mode).toBeNull();
  });

  it("never turns an unsafe source URL into a link", () => {
    const out = mapAskResponse({ answer: "x", citations: [{ label: "bad", source_url: "javascript:alert(1)" }] });
    expect(out.evidence?.citations[0]?.url).toBeNull();
  });

  it("carries provenance and staleness through without inventing values", () => {
    const out = mapAskResponse({
      answer: "x",
      citations: [{ label: "s", publisher: "WHO", licence: "CC", is_stale: true, data_age_days: 40, excerpt: null }],
      answer_mode: "data_only",
    });
    const c = out.evidence?.citations[0];
    expect(c?.organization).toBe("WHO");
    expect(c?.limitations).toContain("40 days");
    expect(c?.excerpt).toBeNull();
    expect(out.answer_mode).toBe("data_only");
  });
});

describe("buildHistory", () => {
  it("excludes errors and in-flight turns and caps the number and length of turns", () => {
    const msgs = [
      { role: "user" as const, content: "dengue in Pakistan" },
      { role: "assistant" as const, content: "boom", error: true },
      { role: "assistant" as const, content: "partial", streaming: true },
      { role: "assistant" as const, content: "a".repeat(5000) },
    ];
    const h = buildHistory(msgs);
    expect(h.map((t) => t.role)).toEqual(["user", "assistant"]);
    expect(h[1]?.content.length).toBe(2000);
    const many = Array.from({ length: 20 }, (_, i) => ({ role: "user" as const, content: `q${i}` }));
    expect(buildHistory(many)).toHaveLength(8);
    expect(buildHistory(many).at(-1)?.content).toBe("q19");
  });
});
