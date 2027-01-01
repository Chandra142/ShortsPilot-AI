import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, Plus, RefreshCw } from "lucide-react";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";
import { formatDuration, formatStatusLabel } from "@/lib/utils";

export function DashboardHome() {
  const [insightsOpen, setInsightsOpen] = useState(false);
  const { data, isLoading, refetch } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => apiFetch<any>("/api/dashboard"),
  });

  if (isLoading || !data) {
    return <p className="text-sm text-muted-foreground">Loading studio...</p>;
  }

  const badgeVariant = data.channel_connected ? "green" : data.channel_status === "expired" ? "amber" : "neutral";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">{data.workspace_name}</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <Badge variant={badgeVariant}>
              {data.channel_connected ? data.channel_handle || "YouTube connected" : data.channel_status === "expired" ? "YouTube reconnect needed" : "YouTube disconnected"}
            </Badge>
            <Badge variant={data.agent_status === "RUNNING" ? "violet" : data.agent_status === "PAUSED" ? "amber" : "neutral"}>
              Agent: {data.agent_status}
            </Badge>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="ghost" size="icon" aria-label="Refresh overview" onClick={() => refetch()}>
            <RefreshCw className="h-4 w-4" />
          </Button>
          <Link to="/app/create">
            <Button><Plus className="h-4 w-4" /> Generate video</Button>
          </Link>
        </div>
      </div>

      {data.channel_status === "expired" && (
        <Card className="flex flex-wrap items-center justify-between gap-3 border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm">
          <span>{data.channel_error || "Your YouTube authorization expired. Reconnect to continue uploading and syncing stats."}</span>
          <Link to="/app/settings"><Button size="sm" variant="outline">Reconnect YouTube</Button></Link>
        </Card>
      )}

      {data.paused_job && (
        <Card className="border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm">
          <strong>Action needed:</strong> A video job paused ({data.paused_job.stage}). {data.paused_job.reason}
        </Card>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-4">
          <div className="text-xs text-muted-foreground">Today's videos</div>
          <div className="mt-1 text-2xl font-semibold">{data.today_generated}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-muted-foreground">Published videos</div>
          <div className="mt-1 text-2xl font-semibold">{data.published_videos}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-muted-foreground">Channel views (30d public)</div>
          <div className="mt-1 text-2xl font-semibold">
            {data.channel_views_30d !== null && data.channel_views_30d !== undefined ? data.channel_views_30d.toLocaleString() : "—"}
          </div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-muted-foreground">Learning phase</div>
          <div className="mt-1 text-xl font-semibold capitalize">{String(data.learning_phase || "exploration").replace(/_/g, " ")}</div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <h2 className="mb-3 text-sm font-semibold">Latest video</h2>
          {data.latest_video ? (
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
              {data.latest_video.has_cover_file && (
                <img
                  src={`/api/videos/${data.latest_video.id}/media/cover`}
                  alt={`Cover for ${data.latest_video.title}`}
                  className="h-36 w-24 rounded-md border border-border object-cover"
                />
              )}
              <div className="space-y-1.5">
                <div className="font-medium">{data.latest_video.title}</div>
                <div className="text-xs text-muted-foreground">
                  {data.latest_video.category_label} • {formatDuration(data.latest_video.duration_seconds)} • {String(data.latest_video.created_at).slice(0, 10)}
                </div>
                <div>
                  <Badge variant={data.latest_video.status === "PUBLISHED" ? "green" : "neutral"}>
                    {formatStatusLabel(data.latest_video.status)}
                  </Badge>
                </div>
                <div className="pt-2">
                  <Link to="/app/library"><Button size="sm" variant="outline">Open library</Button></Link>
                </div>
              </div>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">No videos generated yet. Click Generate video to create your first Short.</p>
          )}
        </Card>

        <Card className="flex flex-col justify-between p-5">
          <div className="space-y-2">
            <h2 className="text-sm font-semibold">Next scheduled activity</h2>
            <div className="text-base font-medium">{data.next_activity?.label}</div>
            <div className="text-xs text-muted-foreground">{data.next_activity?.ist_label}</div>
            <div className="pt-2 text-xs text-muted-foreground">
              Leading category: <span className="font-medium text-foreground">{data.best_category}</span>
            </div>
          </div>
          <div className="pt-4">
            <Link to="/app/schedule"><Button size="sm" variant="outline" className="w-full">Manage schedule</Button></Link>
          </div>
        </Card>
      </div>

      {/* Compact expandable Audience Insights */}
      <Card className="overflow-hidden">
        <button
          type="button"
          onClick={() => setInsightsOpen((v) => !v)}
          className="flex w-full items-center justify-between px-5 py-3.5 text-left text-sm font-medium hover:bg-muted/40"
        >
          <span>Audience insights — {data.best_category}</span>
          {insightsOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </button>
        {insightsOpen && (
          <div className="space-y-4 border-t border-border px-5 py-4 text-sm">
            {!data.has_learning_signal && (
              <p className="rounded-md bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
                Learning audience interests. Rankings update automatically once multiple public videos mature.
              </p>
            )}
            <p className="text-xs text-muted-foreground">
              <strong>Latest decision:</strong> {data.audience_insights.latest_decision_reason}
            </p>
            {data.audience_insights.categories.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted-foreground">
                    <tr>
                      <th className="py-2 pr-4">Category</th>
                      <th className="py-2 pr-4">Videos</th>
                      <th className="py-2 pr-4">Mature public</th>
                      <th className="py-2 pr-4">Median views</th>
                      <th className="py-2 pr-4">Retention</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.audience_insights.categories.map((c: any) => (
                      <tr key={c.category} className="border-b border-border/50">
                        <td className="py-2 pr-4 font-medium">{c.label}</td>
                        <td className="py-2 pr-4">{c.video_count}</td>
                        <td className="py-2 pr-4">{c.mature_video_count}</td>
                        <td className="py-2 pr-4">{c.median_views ?? "—"}</td>
                        <td className="py-2 pr-4">{c.median_retention_pct !== null && c.median_retention_pct !== undefined ? `${c.median_retention_pct.toFixed(1)}%` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}
