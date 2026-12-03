import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { MapPin } from "lucide-react";

import { AppLayout } from "@/components/app-layout";
import { SeriesExplorer } from "@/components/series-explorer";
import {
  BackendStateCard,
  EmptyState,
  ErrorState,
  UnavailableSection,
} from "@/components/data-states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useBackendQuery, useBackendStatus } from "@/lib/api/hooks";
import { api, type ObservationQuery } from "@/lib/api/endpoints";
import { formatValueWithUnit, geographicLevelLabel } from "@/lib/format";
import type { TimeSeriesPoint } from "@/lib/api/types";

export const Route = createFileRoute("/_authenticated/geography")({
  head: () => ({
    meta: [
      { title: "Geographic Explorer — VirusWatch" },
      { name: "description", content: "Compare surveillance indicators across regions with explicit geographic levels." },
      { property: "og:title", content: "Geographic Explorer — VirusWatch" },
      { property: "og:description", content: "Compare surveillance indicators across regions with explicit geographic levels." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: GeographyPage,
});

function GeographyPage() {
  const { status, baseUrl, recheck } = useBackendStatus();
  const [regionId, setRegionId] = useState("");
  const geographies = useBackendQuery(["geographies"], (signal) => api.getGeographies(signal), status);
  const region = geographies.data?.find((g) => g.id === regionId) ?? geographies.data?.[0];
  const levels = Array.from(new Set((geographies.data ?? []).map((g) => g.level)));
  const ready = status === "ready";

  return (
    <AppLayout>
      <div className="space-y-5">
        <BackendStateCard status={status} baseUrl={baseUrl} onRetry={recheck} />

        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {!ready ? (
            <UnavailableSection title="Region selector" endpoint="/api/geographies" />
          ) : geographies.isError ? (
            <div className="md:col-span-2 xl:col-span-3">
              <ErrorState description={geographies.error.message} onRetry={() => geographies.refetch()} />
            </div>
          ) : !geographies.data?.length ? (
            <div className="md:col-span-2 xl:col-span-3">
              <EmptyState title="No regions reported yet" description="No stored observation you can see has a geography." />
            </div>
          ) : (
            geographies.data.map((geo) => (
              <button
                key={geo.id}
                type="button"
                onClick={() => setRegionId(geo.id)}
                aria-pressed={region?.id === geo.id}
                className={`rounded-xl border bg-card p-4 text-left transition-colors ${
                  region?.id === geo.id ? "border-primary/60 ring-1 ring-primary/30" : "border-border hover:border-primary/40"
                }`}
              >
                <div className="flex items-center gap-2">
                  <MapPin className="size-4 text-primary" />
                  <p className="font-medium text-foreground">{geo.name}</p>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">{geographicLevelLabel(geo.level)}</p>
                {geo.country ? <Badge variant="secondary" className="mt-2">{geo.country}</Badge> : null}
              </button>
            ))
          )}
        </div>

        {ready && geographies.data?.length ? (
          <p className="rounded-lg border border-border bg-muted/40 p-3 text-xs text-muted-foreground">
            Geographic levels stored: {levels.map(geographicLevelLabel).join(", ")}. Province and
            district filters and maps are not offered because no sub-national series is stored;
            values are never inferred from national totals. (NIH bulletins print province counts,
            which are kept in each record's provenance but are not separate series.)
          </p>
        ) : null}

        <Card>
          <CardHeader>
            <CardTitle className="text-base">{region ? `Series — ${region.name}` : "Series"}</CardTitle>
            <CardDescription>
              {region ? geographicLevelLabel(region.level) : "Select a region"} · one stored series at a
              time; values are shown only for the geographic unit they represent.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {region ? (
              <SeriesExplorer status={status} filters={{ geography_id: region.id }} emptyTitle="No series for this region" />
            ) : null}
          </CardContent>
        </Card>
      </div>
    </AppLayout>
  );
}
