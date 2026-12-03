import { useEffect, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Loader2, Save } from "lucide-react";

import { ErrorState, TableSkeleton } from "@/components/data-states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import {
  api,
  type NotificationPreferences,
  type NotificationPreferencesIn,
} from "@/lib/api/endpoints";
import { useBackendQuery, type BackendStatus } from "@/lib/api/hooks";
import { formatDateTime } from "@/lib/format";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function defaults(): NotificationPreferencesIn {
  return {
    enabled: false,
    consent: false,
    digest_enabled: true,
    alerts_enabled: false,
    frequency: "weekly",
    timezone: browserTimezone(),
    delivery_time: "08:00",
    weekly_day: 1,
    monthly_day: 1,
    minimum_alert_severity: "possible_anomaly",
    selected_diseases: [],
  };
}

function fromSaved(p: NotificationPreferences): NotificationPreferencesIn {
  return {
    enabled: p.enabled,
    // Consent was recorded when delivery was enabled; the box must be ticked again to re-enable.
    consent: p.enabled,
    digest_enabled: p.digest_enabled,
    alerts_enabled: p.alerts_enabled,
    frequency: p.frequency,
    timezone: p.timezone,
    delivery_time: p.local_time,
    weekly_day: p.weekly_day,
    monthly_day: p.monthly_day,
    minimum_alert_severity: p.minimum_alert_severity,
    selected_diseases: p.selected_diseases,
  };
}

/**
 * Email digest and alert settings, saved to the backend (PUT /api/v1/me/notifications/preferences).
 * The backend decides and sends everything; the browser only edits the user's own settings.
 */
export function NotificationPreferencesForm({ status }: { status: BackendStatus | "checking" }) {
  const queryClient = useQueryClient();
  const saved = useBackendQuery(
    ["notification-preferences"],
    (signal) => api.getNotificationPreferences(signal),
    status,
  );
  const diseases = useBackendQuery(["diseases"], (signal) => api.getDiseases(signal), status);
  const [form, setForm] = useState<NotificationPreferencesIn>(defaults);
  const [busy, setBusy] = useState(false);
  const [nextDelivery, setNextDelivery] = useState<string | null>(null);

  useEffect(() => {
    if (saved.data) setForm(saved.data.preferences ? fromSaved(saved.data.preferences) : defaults());
  }, [saved.data]);

  function set<K extends keyof NotificationPreferencesIn>(key: K, value: NotificationPreferencesIn[K]) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (form.enabled && !form.consent) {
      toast.error("Tick the consent box to turn on email delivery.");
      return;
    }
    setBusy(true);
    try {
      const result = await api.saveNotificationPreferences(form);
      setNextDelivery(result.next_delivery_utc);
      toast.success(form.enabled ? "Email settings saved." : "Settings saved; email delivery is off.");
      void queryClient.invalidateQueries({ queryKey: ["api-base-url", "notification-preferences"] });
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not save your settings.");
    } finally {
      setBusy(false);
    }
  }

  if (saved.isPending) return <TableSkeleton rows={4} />;
  if (saved.isError) {
    return <ErrorState description={saved.error.message} onRetry={() => saved.refetch()} />;
  }
  const verified = saved.data.preferences?.email_verified ?? null;

  return (
    <form onSubmit={submit} className="space-y-5">
      <div className="flex items-start justify-between gap-4 rounded-lg border border-border p-3">
        <div>
          <Label htmlFor="notify-enabled" className="text-sm font-medium">
            Email delivery
          </Label>
          <p className="text-xs text-muted-foreground">
            Sent to your verified account email. Off by default; you can turn it off at any time
            or use the unsubscribe link in every email.
          </p>
          {verified === false ? (
            <p className="mt-1 text-xs text-warning-foreground">
              Your email address is not verified yet; delivery can only be turned on after
              verification.
            </p>
          ) : null}
        </div>
        <Switch
          id="notify-enabled"
          checked={form.enabled}
          onCheckedChange={(v) => set("enabled", v)}
        />
      </div>

      {form.enabled ? (
        <label className="flex items-start gap-2 text-sm">
          <Checkbox
            checked={form.consent}
            onCheckedChange={(v) => set("consent", v === true)}
            className="mt-0.5"
          />
          <span>
            I agree to receive VirusWatch surveillance emails. They summarise reported data and
            statistical flags, which are not confirmed outbreaks or medical advice.
          </span>
        </label>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2">
        <label className="flex items-center gap-2 text-sm">
          <Checkbox
            checked={form.digest_enabled}
            onCheckedChange={(v) => set("digest_enabled", v === true)}
          />
          Regular digest
        </label>
        <label className="flex items-center gap-2 text-sm">
          <Checkbox
            checked={form.alerts_enabled}
            onCheckedChange={(v) => set("alerts_enabled", v === true)}
          />
          Statistical flag alerts
        </label>

        <div className="space-y-1.5">
          <Label className="text-xs text-muted-foreground">Digest frequency</Label>
          <Select value={form.frequency} onValueChange={(v) => set("frequency", v as NotificationPreferencesIn["frequency"])}>
            <SelectTrigger aria-label="Digest frequency">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="daily">Daily</SelectItem>
              <SelectItem value="weekly">Weekly</SelectItem>
              <SelectItem value="monthly">Monthly</SelectItem>
            </SelectContent>
          </Select>
        </div>

        {form.frequency === "weekly" ? (
          <div className="space-y-1.5">
            <Label className="text-xs text-muted-foreground">Day of the week</Label>
            <Select value={String(form.weekly_day)} onValueChange={(v) => set("weekly_day", Number(v))}>
              <SelectTrigger aria-label="Day of the week">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {WEEKDAYS.map((d, i) => (
                  <SelectItem key={d} value={String(i + 1)}>
                    {d}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : form.frequency === "monthly" ? (
          <div className="space-y-1.5">
            <Label htmlFor="monthly-day" className="text-xs text-muted-foreground">
              Day of the month (1–28)
            </Label>
            <Input
              id="monthly-day"
              type="number"
              min={1}
              max={28}
              value={form.monthly_day}
              onChange={(e) => set("monthly_day", Math.min(28, Math.max(1, Number(e.target.value) || 1)))}
            />
          </div>
        ) : (
          <div />
        )}

        <div className="space-y-1.5">
          <Label htmlFor="delivery-time" className="text-xs text-muted-foreground">
            Local delivery time
          </Label>
          <Input
            id="delivery-time"
            type="time"
            value={form.delivery_time}
            onChange={(e) => set("delivery_time", e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="timezone" className="text-xs text-muted-foreground">
            Time zone (IANA name)
          </Label>
          <Input
            id="timezone"
            value={form.timezone}
            onChange={(e) => set("timezone", e.target.value)}
            placeholder="Asia/Karachi"
          />
        </div>

        <div className="space-y-1.5">
          <Label className="text-xs text-muted-foreground">Alert when a series is flagged at least</Label>
          <Select
            value={form.minimum_alert_severity}
            onValueChange={(v) =>
              set("minimum_alert_severity", v as NotificationPreferencesIn["minimum_alert_severity"])
            }
          >
            <SelectTrigger aria-label="Minimum alert level">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="possible_anomaly">Possible anomaly (stronger signal)</SelectItem>
              <SelectItem value="elevated">Elevated (any signal)</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      <div className="space-y-1.5">
        <p className="text-xs text-muted-foreground">
          Diseases (none selected = all diseases with data you may see)
        </p>
        {diseases.isPending ? (
          <TableSkeleton rows={1} />
        ) : diseases.isError ? (
          <p className="text-xs text-destructive">Disease list unavailable: {diseases.error.message}</p>
        ) : (
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            {diseases.data.map((d) => {
              const slug = d.slug ?? d.id;
              const checked = form.selected_diseases.includes(slug);
              return (
                <label key={slug} className="flex items-center gap-1.5 text-sm">
                  <Checkbox
                    checked={checked}
                    onCheckedChange={(v) =>
                      set(
                        "selected_diseases",
                        v === true
                          ? [...form.selected_diseases, slug].slice(0, 20)
                          : form.selected_diseases.filter((x) => x !== slug),
                      )
                    }
                  />
                  {d.name}
                </label>
              );
            })}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? <Loader2 className="animate-spin" /> : <Save />}
          Save settings
        </Button>
        {nextDelivery ? (
          <p className="text-xs text-muted-foreground">
            Next scheduled delivery: {formatDateTime(nextDelivery)}
          </p>
        ) : null}
      </div>
    </form>
  );
}
