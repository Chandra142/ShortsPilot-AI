import { FormEvent, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge, Button, Card, Input, Switch } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

export function SchedulePage() {
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["schedule"],
    queryFn: () => apiFetch<any>("/api/schedule"),
  });
  const [form, setForm] = useState<any>(null);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    if (data && !form) {
      setForm({
        automation_enabled: data.automation_enabled,
        daily_video_limit: data.daily_video_limit,
        generation_time_1: data.generation_time_1,
        generation_time_2: data.generation_time_2,
        publish_time_1: data.publish_time_1,
        publish_time_2: data.publish_time_2,
        analytics_sync_time: data.analytics_sync_time,
        review_required_before_publish: data.review_required_before_publish,
        audience_learning_enabled: data.audience_learning_enabled,
        allow_content_series: data.allow_content_series,
      });
    }
  }, [data, form]);

  async function save(e: FormEvent) {
    e.preventDefault();
    setMsg("");
    await apiFetch("/api/schedule", { method: "PATCH", body: JSON.stringify(form) });
    setMsg("Schedule saved.");
    qc.invalidateQueries({ queryKey: ["schedule"] });
    qc.invalidateQueries({ queryKey: ["dashboard"] });
  }

  if (!data || !form) {
    return <p className="text-sm text-muted-foreground">Loading schedule...</p>;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Schedule</h1>
          <p className="text-xs text-muted-foreground">
            Timezone: {data.timezone} • Next activity: {data.next_activity?.label} ({data.next_activity?.ist_label})
          </p>
        </div>
        <Badge variant={form.automation_enabled ? "green" : "neutral"}>
          Automation {form.automation_enabled ? "On" : "Off"}
        </Badge>
      </div>

      <Card className="p-6">
        <form onSubmit={save} className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
            <div className="flex items-center gap-3">
              <Switch checked={form.automation_enabled} onCheckedChange={(v) => setForm({ ...form, automation_enabled: v })} label="Daily automation" />
              <span className="text-sm font-medium">Daily automation</span>
            </div>
            <div className="flex items-center gap-3">
              <Switch checked={form.audience_learning_enabled} onCheckedChange={(v) => setForm({ ...form, audience_learning_enabled: v })} label="Audience learning" />
              <span className="text-sm font-medium">Audience learning</span>
            </div>
            <div className="flex items-center gap-3">
              <Switch checked={form.review_required_before_publish} onCheckedChange={(v) => setForm({ ...form, review_required_before_publish: v })} label="Require review" />
              <span className="text-sm font-medium">Require review</span>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <div><label className="mb-1 block text-xs">Gen 1</label><Input value={form.generation_time_1} onChange={(e) => setForm({ ...form, generation_time_1: e.target.value })} /></div>
            <div><label className="mb-1 block text-xs">Publish 1</label><Input value={form.publish_time_1} onChange={(e) => setForm({ ...form, publish_time_1: e.target.value })} /></div>
            <div><label className="mb-1 block text-xs">Gen 2</label><Input value={form.generation_time_2} onChange={(e) => setForm({ ...form, generation_time_2: e.target.value })} /></div>
            <div><label className="mb-1 block text-xs">Publish 2</label><Input value={form.publish_time_2} onChange={(e) => setForm({ ...form, publish_time_2: e.target.value })} /></div>
            <div><label className="mb-1 block text-xs">Analytics</label><Input value={form.analytics_sync_time} onChange={(e) => setForm({ ...form, analytics_sync_time: e.target.value })} /></div>
            <div><label className="mb-1 block text-xs">Daily limit</label><Input type="number" min={1} max={4} value={form.daily_video_limit} onChange={(e) => setForm({ ...form, daily_video_limit: Number(e.target.value) })} /></div>
          </div>

          <Button type="submit">Save schedule</Button>
          {msg && <span className="ml-3 text-xs text-emerald-500">{msg}</span>}
        </form>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-5">
          <h2 className="mb-3 text-sm font-semibold">Upcoming approved / scheduled videos</h2>
          {(data.upcoming_videos || []).length === 0 ? (
            <p className="text-xs text-muted-foreground">No approved videos waiting.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {data.upcoming_videos.map((v: any) => (
                <li key={v.id} className="flex justify-between gap-2">
                  <span className="truncate">{v.title}</span>
                  <Badge variant="neutral">{v.status}</Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="p-5">
          <h2 className="mb-3 text-sm font-semibold">Upcoming series episodes</h2>
          {(data.upcoming_episodes || []).length === 0 ? (
            <p className="text-xs text-muted-foreground">No active series episodes queued.</p>
          ) : (
            <ul className="space-y-2 text-xs">
              {data.upcoming_episodes.map((e: any, i: number) => (
                <li key={i} className="rounded-md border border-border p-2.5">
                  <strong>Part {e.episode_number}/{e.total}:</strong> {e.topic}
                  {e.is_fictional && <span className="ml-1 text-muted-foreground">(fictional)</span>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
