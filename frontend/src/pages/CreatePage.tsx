import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

const STAGES = [
  "Preparing script",
  "Creating narration",
  "Collecting visuals",
  "Editing video",
  "Checking quality",
  "Ready",
];

export function CreatePage() {
  const { data: dash } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => apiFetch<any>("/api/dashboard"),
  });
  const { data: jobsData } = useQuery({
    queryKey: ["jobs-status"],
    queryFn: () =>
      apiFetch<{
        worker_online?: boolean;
        cloud_worker_configured?: boolean;
        worker_last_seen_at?: string | null;
        jobs: any[];
      }>("/api/jobs"),
    refetchInterval: 15000,
  });
  const cloudWorkerReady = Boolean(jobsData?.cloud_worker_configured);
  const workerOffline = jobsData !== undefined && jobsData.worker_online === false && !cloudWorkerReady;
  const [topic, setTopic] = useState("");
  const [category, setCategory] = useState("auto");
  const [language, setLanguage] = useState("hi");
  const [contentStyle, setContentStyle] = useState("motivational_storytelling");
  const [formatType, setFormatType] = useState("standalone");
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [progress, setProgress] = useState<any>(null);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!activeJobId) return;
    const es = new EventSource(`/api/jobs/${activeJobId}/events`, { withCredentials: true });
    es.onmessage = (evt) => {
      try {
        setProgress(JSON.parse(evt.data));
      } catch {
        /* ignore malformed chunk */
      }
    };
    es.addEventListener("done", (evt: any) => {
      try {
        setProgress(JSON.parse(evt.data));
      } catch {
        /* ignore */
      }
      es.close();
    });
    es.onerror = () => es.close();
    return () => es.close();
  }, [activeJobId]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const res = await apiFetch<{ job_id: string; status: string; stage: string }>("/api/jobs", {
        method: "POST",
        body: JSON.stringify({
          topic,
          category,
          language,
          content_style: contentStyle,
          format_type: formatType,
        }),
      });
      setActiveJobId(res.job_id);
      setProgress({ stage: res.stage, status: res.status, progress_pct: 5 });
    } catch (err: any) {
      setError(err.message || "Could not start generation.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Create video</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Leave the topic blank to let your AI agent choose an unused idea from its learning rotation.
        </p>
      </div>

      {cloudWorkerReady && (
        <Card className="border-primary/30 bg-primary/10 px-4 py-3 text-xs leading-relaxed text-foreground">
          <span className="font-semibold text-primary">Cloud render worker enabled</span> — New jobs automatically
          dispatch to GitHub Actions (FFmpeg + Noto Devanagari fonts, no laptop needed).
        </Card>
      )}

      {workerOffline && (
        <Card className="border-amber-500/40 bg-amber-500/10 p-4 text-xs leading-relaxed text-amber-800 dark:text-amber-200">
          <div className="font-semibold">Rendering worker offline</div>
          <p className="mt-1">
            No FFmpeg background worker has checked in recently. Enable the free GitHub Actions cloud worker
            (set <code className="rounded bg-background/60 px-1 py-0.5">DATABASE_URL</code> &amp;{" "}
            <code className="rounded bg-background/60 px-1 py-0.5">CREDENTIALS_ENCRYPTION_KEY</code> in GitHub
            Secrets plus <code className="rounded bg-background/60 px-1 py-0.5">GITHUB_DISPATCH_TOKEN</code> on Render),
            or run <code className="rounded bg-background/60 px-1 py-0.5">python -m workers.worker</code> locally.
          </p>
        </Card>
      )}

      <Card className="p-6">
        <form onSubmit={submit} className="space-y-4">
          <div>
            <label className="mb-1 block text-xs font-medium" htmlFor="topic-in">Topic (optional)</label>
            <Input
              id="topic-in"
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="e.g. दस मिनट की सच्ची शुरुआत"
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium" htmlFor="cat-sel">Category</label>
              <select
                id="cat-sel"
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
              >
                <option value="auto">Automatic (learning rotation)</option>
                {(dash?.categories_available || []).map((c: any) => (
                  <option key={c.key} value={c.key}>{c.label}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium" htmlFor="lang-sel">Language</label>
              <select
                id="lang-sel"
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
              >
                <option value="hi">Hindi</option>
                <option value="en">English</option>
              </select>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium" htmlFor="style-sel">Content style</label>
              <select
                id="style-sel"
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
                value={contentStyle}
                onChange={(e) => setContentStyle(e.target.value)}
              >
                <option value="motivational_storytelling">Motivational storytelling</option>
                <option value="practical_advice">Practical takeaway</option>
                <option value="emotional_reflection">Emotional reflection</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium" htmlFor="fmt-sel">Format</label>
              <select
                id="fmt-sel"
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
                value={formatType}
                onChange={(e) => setFormatType(e.target.value)}
              >
                <option value="standalone">Standalone Short</option>
                <option value="auto_series">Automatic series</option>
                <option value="two_part">2-part story</option>
                <option value="three_part">3-part story</option>
              </select>
            </div>
          </div>

          {error && <p className="rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-500">{error}</p>}

          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting ? "Queuing..." : "Generate video"}
          </Button>
        </form>
      </Card>

      {progress && (
        <Card className="space-y-4 p-6">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium">{progress.stage || "Queued"}</span>
            <Badge variant={progress.status === "READY_FOR_REVIEW" ? "green" : progress.status?.startsWith("PAUSED") ? "amber" : "violet"}>
              {Math.round(progress.progress_pct || 0)}%
            </Badge>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
            <div className="h-full bg-primary transition-all" style={{ width: `${Math.min(100, progress.progress_pct || 0)}%` }} />
          </div>
          <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
            {STAGES.map((st) => (
              <span key={st} className={progress.stage === st ? "font-medium text-foreground" : ""}>{st}</span>
            ))}
          </div>
          {progress.retry_reason && (
            <p className="text-xs text-amber-600 dark:text-amber-400">{progress.retry_reason}</p>
          )}
          {progress.video_id && (
            <div className="space-y-3 pt-2">
              <video
                src={`/api/videos/${progress.video_id}/media/video`}
                controls
                className="max-h-96 rounded-md border border-border"
              />
              <Link to="/app/library"><Button size="sm" variant="outline">View in Library</Button></Link>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
