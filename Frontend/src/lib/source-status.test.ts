import { describe, expect, it } from "vitest";

import {
  formatInterval,
  formatReportingDate,
  freshnessTone,
  frequencyLabel,
  latestPeriodLabel,
  nextCheckText,
  runStatusLabel,
} from "./source-status";

describe("formatReportingDate", () => {
  it("keeps the calendar date of a date-only value in every time zone", () => {
    const expected = new Date(2026, 10, 8).toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
    });
    expect(formatReportingDate("2026-11-08")).toBe(expected);
  });

  it("renders missing values as a dash and passes unexpected text through", () => {
    expect(formatReportingDate(null)).toBe("—");
    expect(formatReportingDate("2026-W45")).toBe("2026-W45");
  });
});

describe("labels", () => {
  it("names the publisher's cadence and never claims real-time", () => {
    expect(frequencyLabel("weekly")).toBe("Weekly");
    expect(frequencyLabel("static")).toBe("Does not update");
    expect(frequencyLabel(null)).toBe("Not verified");
    for (const f of ["daily", "weekly", "monthly", "irregular", "static", null]) {
      expect(frequencyLabel(f).toLowerCase()).not.toMatch(/live|real[- ]time/);
    }
  });

  it("describes the latest reporting period, not the current date", () => {
    expect(latestPeriodLabel("2026-11-08", "weekly")).toMatch(/^Week ending /);
    expect(latestPeriodLabel("2026-10-31", "monthly")).toMatch(/^Period ending /);
    expect(latestPeriodLabel(null, "weekly")).toBe("No data yet");
  });

  it("maps freshness to tones", () => {
    expect(freshnessTone("fresh").tone).toBe("positive");
    expect(freshnessTone("delayed").tone).toBe("warning");
    expect(freshnessTone("stale").tone).toBe("destructive");
    expect(freshnessTone("whatever").label).toBe("Freshness unknown");
  });

  it("formats intervals and run statuses", () => {
    expect(formatInterval(720)).toBe("every 12 h");
    expect(formatInterval(1440)).toBe("every 1 d");
    expect(formatInterval(45)).toBe("every 45 min");
    expect(formatInterval(null)).toBe("—");
    expect(runStatusLabel("skipped_unchanged")).toBe("No new data from publisher");
    expect(runStatusLabel(null)).toBe("Never fetched");
  });
});

describe("nextCheckText", () => {
  const now = new Date("2026-11-13T12:00:00Z");
  const auto = { acquisition: "automatic", auto_fetch: true, enabled: true };

  it("counts down to the next scheduled check", () => {
    expect(nextCheckText({ ...auto, next_scheduled_fetch: "2026-11-13T23:00:00Z" }, now)).toBe(
      "In 11 h",
    );
    expect(nextCheckText({ ...auto, next_scheduled_fetch: "2026-11-13T12:20:00Z" }, now)).toBe(
      "In 20 min",
    );
  });

  it("is honest about overdue, paused and unscheduled sources", () => {
    expect(
      nextCheckText(
        { ...auto, next_scheduled_fetch: "2026-11-13T09:00:00Z", next_fetch_overdue: true },
        now,
      ),
    ).toMatch(/Overdue/);
    expect(nextCheckText({ ...auto, auto_fetch: false }, now)).toBe("Automatic checks paused");
    expect(nextCheckText({ acquisition: "manual_upload" }, now)).toBe(
      "Not scheduled (manual upload)",
    );
    expect(nextCheckText({ acquisition: "not_connected" }, now)).toBe(
      "Not scheduled (no connector)",
    );
  });
});
