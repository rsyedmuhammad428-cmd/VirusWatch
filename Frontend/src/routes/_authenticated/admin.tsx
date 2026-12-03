import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Check, ExternalLink, Loader2, Lock, Play, RefreshCw, ShieldCheck, X } from "lucide-react";

import { AppLayout } from "@/components/app-layout";
import { BackendStateCard, EmptyState, ErrorState, TableSkeleton } from "@/components/data-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api, type AdminJob, type DocumentStage } from "@/lib/api/endpoints";
import { useBackendStatus } from "@/lib/api/hooks";
import { formatDateTime } from "@/lib/format";
import { useAdminStatus } from "@/lib/use-admin-role";

export const Route = createFileRoute("/_authenticated/admin")({
  head: () => ({
    meta: [
      { title: "Administration — VirusWatch" },
      { name: "description", content: "Administrative console — restricted to authorized administrators." },
      { property: "og:title", content: "Administration — VirusWatch" },
      { property: "og:description", content: "Administrative console — restricted to authorized administrators." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: AdminPage,
});

/** While a job or refresh is running, re-read its status this often (ms). */
const POLL_MS = 5_000;

function AdminPage() {
  const { status, baseUrl, recheck } = useBackendStatus();
  // Authorization boundary: the backend re-checks the admin role on every admin endpoint;
  // this check only decides what the page shows.
  const { isAdmin, isPending, error } = useAdminStatus();

  if (status !== "ready") {
    return (
      <AppLayout>
        <BackendStateCard status={status} baseUrl={baseUrl} onRetry={recheck} />
      </AppLayout>
    );
  }

  if (isPending) {
    return (
      <AppLayout>
        <div className="h-40 animate-pulse rounded-xl bg-muted" />
      </AppLayout>
    );
  }

  if (!isAdmin) {
    return (
      <AppLayout>
        <Card className="mx-auto max-w-lg">
          <CardHeader className="items-center text-center">
            <span className="mx-auto flex size-12 items-center justify-center rounded-full bg-destructive/10 text-destructive">
              <Lock className="size-5" />
            </span>
            <CardTitle>Administrator authorization required</CardTitle>
            <CardDescription>
              {error
                ? `Your role could not be checked: ${error.message}`
                : "This console is restricted to users holding the administrator role. The role is stored and enforced server-side; requesting access is done outside the app."}
            </CardDescription>
          </CardHeader>
        </Card>
      </AppLayout>
    );
  }

  return (
    <AppLayout>
      <div className="space-y-5">
        <Card>
          <CardHeader className="flex-row items-center gap-3 space-y-0">
            <span className="flex size-10 items-center justify-center rounded-full bg-primary/10 text-primary">
              <ShieldCheck className="size-5" />
            </span>
            <div>
              <CardTitle className="text-base">Administrative console</CardTitle>
              <CardDescription>
                Signed in with the administrator role — the backend re-checks it on every action.
              </CardDescription>
            </div>
            <Badge variant="outline" className="ml-auto border-positive/30 bg-positive/10 text-positive-foreground">
              admin
            </Badge>
          </CardHeader>
        </Card>

        <DocumentProcessing />
        <IngestionManagement />
      </div>
    </AppLayout>
  );
}

// --- Document processing -----------------------------------------------------------------

const STAGE_LABEL: Record<DocumentStage, string> = {
  not_ingested: "Not ingested",
  requires_review: "Requires review",
  indexed: "Indexed (approved)",
  approved_without_chunks: "Approved, no text",
  rejected: "Rejected",
  superseded: "Superseded",
};

function StageBadge({ stage }: { stage: DocumentStage }) {
  const tone =
    stage === "indexed"
      ? "border-positive/30 bg-positive/10 text-positive-foreground"
      : stage === "requires_review" || stage === "approved_without_chunks"
        ? "border-warning/40 bg-warning/10 text-warning-foreground"
        : stage === "rejected"
          ? "border-destructive/40 bg-destructive/10 text-destructive"
          : "border-border bg-muted text-muted-foreground";
  return (
    <Badge variant="outline" className={tone}>
      {STAGE_LABEL[stage] ?? stage}
    </Badge>
  );
}

function JobStatusBadge({ status }: { status: AdminJob["status"] }) {
  const tone =
    status === "succeeded"
      ? "border-positive/30 bg-positive/10 text-positive-foreground"
      : status === "failed"
        ? "border-destructive/40 bg-destructive/10 text-destructive"
        : "border-warning/40 bg-warning/10 text-warning-foreground";
  return (
    <Badge variant="outline" className={tone}>
      {status === "running" ? "Running" : status === "succeeded" ? "Completed" : status === "failed" ? "Failed" : status}
    </Badge>
  );
}

function DocumentProcessing() {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);

  const jobs = useQuery({
    queryKey: ["admin", "jobs"],
    queryFn: ({ signal }) => api.admin.jobs(signal),
    refetchInterval: (query) =>
      query.state.data?.some((j) => j.status === "running") ? POLL_MS : false,
  });
  const jobRunning = jobs.data?.some((j) => j.status === "running") ?? false;
  const catalog = useQuery({
    queryKey: ["admin", "catalog"],
    queryFn: ({ signal }) => api.admin.catalog(signal),
    refetchInterval: jobRunning ? POLL_MS : false,
  });
  const documents = useQuery({
    queryKey: ["admin", "documents"],
    queryFn: ({ signal }) => api.admin.documents(signal),
    refetchInterval: jobRunning ? POLL_MS : false,
  });

  function invalidate() {
    void queryClient.invalidateQueries({ queryKey: ["admin"] });
  }

  async function ingest(source: string) {
    setBusy(`ingest:${source}`);
    try {
      const accepted = await api.admin.ingestDocuments(source);
      toast(accepted.message);
      invalidate();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not start processing.");
    } finally {
      setBusy(null);
    }
  }

  async function review(id: string, decision: "approved" | "rejected" | "pending") {
    setBusy(`review:${id}`);
    try {
      await api.admin.reviewDocument(id, decision);
      toast.success(
        decision === "approved"
          ? "Approved — the AI assistant can now cite this document."
          : decision === "rejected"
            ? "Rejected — the AI assistant will not use this document."
            : "Returned to review.",
      );
      invalidate();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Review failed.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3 space-y-0">
        <div>
          <CardTitle className="text-base">Document processing</CardTitle>
          <CardDescription>
            Official guidance documents for the AI assistant. Only documents in the reviewed
            catalog can be processed; each one stays out of AI answers until you approve it.
          </CardDescription>
        </div>
        <Button size="sm" onClick={() => ingest("all")} disabled={jobRunning || busy !== null}>
          {busy === "ingest:all" || jobRunning ? <Loader2 className="animate-spin" /> : <Play />}
          {jobRunning ? "Processing…" : "Process all"}
        </Button>
      </CardHeader>
      <CardContent className="space-y-6">
        <section className="space-y-2">
          <h3 className="text-sm font-semibold">Catalog</h3>
          {catalog.isPending ? (
            <TableSkeleton rows={4} />
          ) : catalog.isError ? (
            <ErrorState description={catalog.error.message} onRetry={() => catalog.refetch()} />
          ) : (
            <div className="overflow-x-auto rounded-lg border border-border">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>Document</TableHead>
                    <TableHead>Publisher</TableHead>
                    <TableHead>Stage</TableHead>
                    <TableHead className="text-right">Action</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {catalog.data.map((entry) => (
                    <TableRow key={entry.slug}>
                      <TableCell>
                        <a
                          href={entry.url}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="inline-flex items-center gap-1 font-medium hover:underline"
                        >
                          {entry.title}
                          <ExternalLink className="size-3" />
                        </a>
                        <p className="text-xs text-muted-foreground">
                          {entry.document_type.replaceAll("_", " ")}
                          {entry.disease ? ` · ${entry.disease.replaceAll("_", " ")}` : ""}
                        </p>
                      </TableCell>
                      <TableCell className="text-sm">{entry.publisher}</TableCell>
                      <TableCell>
                        <StageBadge stage={entry.stage} />
                      </TableCell>
                      <TableCell className="text-right">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => ingest(entry.slug)}
                          disabled={jobRunning || busy !== null}
                        >
                          {busy === `ingest:${entry.slug}` ? <Loader2 className="animate-spin" /> : <RefreshCw />}
                          {entry.stage === "not_ingested" ? "Process" : "Re-check"}
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </section>

        <section className="space-y-2">
          <h3 className="text-sm font-semibold">Stored documents</h3>
          {documents.isPending ? (
            <TableSkeleton rows={3} />
          ) : documents.isError ? (
            <ErrorState description={documents.error.message} onRetry={() => documents.refetch()} />
          ) : documents.data.length === 0 ? (
            <EmptyState
              title="No documents stored yet"
              description="Process a catalog entry above. Its text is extracted, split into passages and embedded, then waits here for review."
            />
          ) : (
            <div className="overflow-x-auto rounded-lg border border-border">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>Document</TableHead>
                    <TableHead>Passages</TableHead>
                    <TableHead>Stage</TableHead>
                    <TableHead>Updated</TableHead>
                    <TableHead className="text-right">Review</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {documents.data.map((doc) => {
                    const locked = doc.review_status === "superseded";
                    const reviewing = busy === `review:${doc.id}`;
                    return (
                      <TableRow key={doc.id}>
                        <TableCell>
                          <p className="font-medium">{doc.title}</p>
                          <p className="text-xs text-muted-foreground">{doc.publisher}</p>
                          {doc.restricted_source ? (
                            <p className="mt-1 text-xs text-destructive">
                              Publisher's data is restricted ({doc.restricted_source}); approval is
                              blocked until redistribution permission is recorded.
                            </p>
                          ) : null}
                        </TableCell>
                        <TableCell className="tnum">{doc.chunk_count}</TableCell>
                        <TableCell>
                          <StageBadge stage={doc.stage} />
                        </TableCell>
                        <TableCell className="tnum text-sm">{formatDateTime(doc.updated_at)}</TableCell>
                        <TableCell className="text-right">
                          {locked ? (
                            <span className="text-xs text-muted-foreground">Replaced by a newer version</span>
                          ) : (
                            <div className="flex justify-end gap-1.5">
                              {doc.review_status !== "approved" ? (
                                <Button
                                  size="sm"
                                  variant="outline"
                                  disabled={reviewing || !!doc.restricted_source || doc.chunk_count === 0}
                                  onClick={() => review(doc.id, "approved")}
                                >
                                  {reviewing ? <Loader2 className="animate-spin" /> : <Check />}
                                  Approve
                                </Button>
                              ) : null}
                              {doc.review_status !== "rejected" ? (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  disabled={reviewing}
                                  onClick={() => review(doc.id, "rejected")}
                                >
                                  <X />
                                  Reject
                                </Button>
                              ) : (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  disabled={reviewing}
                                  onClick={() => review(doc.id, "pending")}
                                >
                                  Reopen
                                </Button>
                              )}
                            </div>
                          )}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
          )}
        </section>

        <section className="space-y-2">
          <h3 className="text-sm font-semibold">Processing jobs</h3>
          <p className="text-xs text-muted-foreground">
            A job downloads, extracts, splits and embeds each document in one step; only its overall
            state (running, completed, failed) and per-document outcome are recorded.
          </p>
          {jobs.isPending ? (
            <TableSkeleton rows={2} />
          ) : jobs.isError ? (
            <ErrorState description={jobs.error.message} onRetry={() => jobs.refetch()} />
          ) : jobs.data.length === 0 ? (
            <EmptyState title="No processing jobs yet" description="Jobs appear here once processing starts." />
          ) : (
            <ul className="space-y-2">
              {jobs.data.map((job) => (
                <li key={job.id} className="rounded-lg border border-border p-3 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <JobStatusBadge status={job.status} />
                    <span className="tnum text-muted-foreground">
                      Started {formatDateTime(job.started_at)}
                      {job.completed_at ? ` · finished ${formatDateTime(job.completed_at)}` : ""}
                    </span>
                    <span className="ml-auto text-xs text-muted-foreground">
                      filter: {job.details?.filter ?? "—"}
                    </span>
                  </div>
                  {job.error_summary ? (
                    <p className="mt-1.5 text-xs text-destructive">{job.error_summary}</p>
                  ) : null}
                  {job.details?.results?.length ? (
                    <ul className="mt-2 space-y-0.5 text-xs">
                      {job.details.results.map((r) => (
                        <li key={r.slug} className="flex flex-wrap gap-x-2">
                          <span className="font-medium">{r.slug}</span>
                          <span className="text-muted-foreground">
                            {r.status.replaceAll("_", " ")}
                            {r.chunks_written ? ` · ${r.chunks_written} passages` : ""}
                          </span>
                          {r.error ? <span className="text-destructive">{r.error}</span> : null}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>
      </CardContent>
    </Card>
  );
}

// --- Ingestion management ------------------------------------------------------------------

function IngestionManagement() {
  const queryClient = useQueryClient();
  const [refreshing, setRefreshing] = useState<string | null>(null);
  const runs = useQuery({
    queryKey: ["admin", "ingestion-runs"],
    queryFn: ({ signal }) => api.admin.ingestionRuns(signal),
    refetchInterval: (query) =>
      refreshing || query.state.data?.some((r) => r.status === "running") ? POLL_MS : false,
  });
  const sources = useQuery({
    queryKey: ["admin", "sources"],
    queryFn: ({ signal }) => api.getSources(signal),
  });

  async function refresh(slug: string) {
    setRefreshing(slug);
    try {
      const accepted = await api.refreshSource(slug);
      toast(accepted.message);
      window.setTimeout(() => {
        setRefreshing(null);
        void queryClient.invalidateQueries({ queryKey: ["admin"] });
      }, 60_000);
    } catch (error) {
      setRefreshing(null);
      toast.error(error instanceof Error ? error.message : "Could not start the refresh.");
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Ingestion and sources</CardTitle>
        <CardDescription>
          Fetch a source now, and inspect every recent run including its error text. Re-fetching
          never duplicates data: unchanged downloads are skipped and existing rows are updated in
          place. Licence and access settings are on the{" "}
          <Link to="/data-sources" className="font-medium text-primary hover:underline">
            Data Sources
          </Link>{" "}
          page.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <section className="space-y-2">
          <h3 className="text-sm font-semibold">Sources</h3>
          {sources.isPending ? (
            <TableSkeleton rows={3} />
          ) : sources.isError ? (
            <ErrorState description={sources.error.message} onRetry={() => sources.refetch()} />
          ) : (
            <div className="flex flex-wrap gap-2">
              {sources.data.map((source) => {
                const slug = source.slug ?? source.id;
                const connected = source.acquisition === "automatic" || source.acquisition === "manual_upload";
                return (
                  <div key={slug} className="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm">
                    <span className="font-medium">{source.name}</span>
                    <Badge variant="outline">{source.enabled ? "enabled" : "disabled"}</Badge>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!connected || !source.enabled || refreshing !== null}
                      title={!connected ? "No connector is implemented for this source." : undefined}
                      onClick={() => refresh(slug)}
                    >
                      {refreshing === slug ? <Loader2 className="animate-spin" /> : <RefreshCw />}
                      Fetch now
                    </Button>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <section className="space-y-2">
          <h3 className="text-sm font-semibold">Recent ingestion runs</h3>
          {runs.isPending ? (
            <TableSkeleton rows={4} />
          ) : runs.isError ? (
            <ErrorState description={runs.error.message} onRetry={() => runs.refetch()} />
          ) : runs.data.length === 0 ? (
            <EmptyState title="No ingestion runs yet" description="Runs appear after the first fetch." />
          ) : (
            <div className="overflow-x-auto rounded-lg border border-border">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>Source</TableHead>
                    <TableHead>Started</TableHead>
                    <TableHead>Trigger</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Rows (new / revised / rejected)</TableHead>
                    <TableHead>Error</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {runs.data.map((run) => (
                    <TableRow key={run.run_id}>
                      <TableCell className="font-medium">{run.source_name}</TableCell>
                      <TableCell className="tnum text-sm">{formatDateTime(run.started_at)}</TableCell>
                      <TableCell className="text-sm">
                        {run.triggered_by}
                        {run.dry_run ? " (dry run)" : ""}
                      </TableCell>
                      <TableCell>
                        <Badge
                          variant="outline"
                          className={
                            run.status === "failed"
                              ? "border-destructive/40 bg-destructive/10 text-destructive"
                              : run.status === "partial" || run.status === "running"
                                ? "border-warning/40 bg-warning/10 text-warning-foreground"
                                : "border-positive/30 bg-positive/10 text-positive-foreground"
                          }
                        >
                          {run.status.replaceAll("_", " ")}
                        </Badge>
                      </TableCell>
                      <TableCell className="tnum text-sm">
                        {run.records_inserted} / {run.records_updated} / {run.records_rejected}
                      </TableCell>
                      <TableCell className="max-w-xs text-xs text-destructive">
                        {run.error_summary ?? <span className="text-muted-foreground">—</span>}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </section>
      </CardContent>
    </Card>
  );
}
