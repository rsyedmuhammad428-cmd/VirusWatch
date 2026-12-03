import { BarChart3, ExternalLink, Lock } from "lucide-react";

import { MultiSeriesLineChart, SimpleBarChart } from "@/components/charts";
import { Badge } from "@/components/ui/badge";
import type { ChartAnswer } from "@/lib/api/types";

/**
 * Renders an AI Chart Intelligence answer. Every plotted value comes from the response's
 * `series[].points` (stored observations); this component never computes or fills values.
 */
export function ChartAnswerCard({ answer }: { answer: ChartAnswer }) {
  const i = answer.interpretation;
  const understood = [
    i.disease_label && `disease: ${i.disease_label}`,
    i.countries.length ? `geography: ${i.countries.join(", ")}` : null,
    i.indicator_label &&
      `indicator: ${i.indicator_label}${i.indicator_from_question ? "" : " (default)"}`,
    i.pathogen && `pathogen: ${i.pathogen}`,
    i.surveillance_stream && i.surveillance_stream !== "undefined"
      ? `stream: ${i.surveillance_stream}`
      : null,
    i.source && `source: ${i.source}`,
    `period: ${i.period}`,
  ].filter(Boolean) as string[];

  return (
    <div className="space-y-3 rounded-xl border border-border bg-background p-4">
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <BarChart3 className="size-4 text-primary" />
        <span className="font-medium">Understood as</span>
        {understood.map((u) => (
          <Badge key={u} variant="outline">
            {u}
          </Badge>
        ))}
      </div>

      {answer.status !== "ok" || !answer.chart ? (
        <div className="space-y-2 text-sm">
          <p>{answer.message}</p>
          {answer.available_series?.length ? (
            <div>
              <p className="text-xs text-muted-foreground">
                Stored series you could ask about instead:
              </p>
              <ul className="list-disc pl-5 text-xs text-muted-foreground">
                {answer.available_series.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {answer.notes?.map((n) => (
            <p key={n} className="text-xs text-muted-foreground">
              {n}
            </p>
          ))}
        </div>
      ) : (
        <>
          <div>
            <p className="font-medium text-foreground">{answer.chart.title}</p>
            <p className="text-xs text-muted-foreground">
              {answer.chart.y_label} · {answer.chart.x_label}
            </p>
          </div>
          {answer.chart.type === "bar" && answer.chart.bars?.length ? (
            <SimpleBarChart
              data={answer.chart.bars}
              unit={answer.chart.unit}
              height={Math.max(140, answer.chart.bars.length * 40)}
            />
          ) : (
            <MultiSeriesLineChart series={answer.chart.series} unit={answer.chart.unit} />
          )}
          <div className="space-y-1.5 text-sm leading-relaxed">
            {answer.explanation?.map((e) => (
              <p key={e}>{e}</p>
            ))}
          </div>
          {answer.citations?.length ? (
            <div className="space-y-1">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Database evidence
              </p>
              <ul className="space-y-1 text-xs">
                {answer.citations.map((c) => (
                  <li
                    key={c.series}
                    className="rounded-md border border-border bg-muted/40 px-2.5 py-1.5"
                  >
                    <span className="font-medium">{c.source}</span> · {c.series} ·{" "}
                    {c.observations_used} observations · {c.reporting_periods} · retrieved{" "}
                    {c.retrieved}
                    {c.source_page ? (
                      <a
                        href={c.source_page}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="ml-1 inline-flex items-center gap-0.5 text-primary hover:underline"
                      >
                        source <ExternalLink className="size-3" />
                      </a>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {answer.limitations?.length ? (
            <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
              {answer.limitations.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          ) : null}
        </>
      )}

      {answer.excluded_sources.length ? (
        <p className="flex items-center gap-1 text-xs text-muted-foreground">
          <Lock className="size-3" /> Not used (permission pending):{" "}
          {answer.excluded_sources.join(", ")}.
        </p>
      ) : null}
      <p className="text-[11px] text-muted-foreground">
        Values and wording are computed from stored observations; no AI model generates chart
        values.
      </p>
    </div>
  );
}
