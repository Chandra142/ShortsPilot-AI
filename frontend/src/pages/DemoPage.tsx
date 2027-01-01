import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Logo, ThemeToggle } from "@/components/Brand";
import { StudioBackdrop } from "@/components/StudioBackdrop";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";
import { formatDuration, formatStatusLabel } from "@/lib/utils";

export function DemoPage() {
  const [simMessage, setSimMessage] = useState("");
  const { data, isLoading, error } = useQuery({
    queryKey: ["demo-overview"],
    queryFn: () => apiFetch<any>("/api/demo/overview"),
  });

  async function runSimulatedCreate() {
    const res = await apiFetch<{ message: string }>("/api/demo/simulate-create", { method: "POST" });
    setSimMessage(res.message);
  }

  return (
    <div className="relative min-h-screen bg-background text-foreground">
      <StudioBackdrop variant="subtle" />
      <header className="sticky top-0 z-20 border-b border-border/80 bg-background/80 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <Link to="/"><Logo /></Link>
            <Badge variant="amber">DEMO MODE — SIMULATED DATA</Badge>
          </div>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <Link to="/register"><Button size="sm">Get started</Button></Link>
          </div>
        </div>
      </header>

      <main className="relative z-10 mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        <Card className="border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-700 dark:text-amber-300">
          {data?.demo_notice || "Simulated demonstration data — isolated from production channels, API keys, and FFmpeg workers."}
        </Card>

        {isLoading && <p className="text-sm text-muted-foreground">Loading demo workspace...</p>}
        {error && <p className="text-sm text-rose-500">Demo mode is currently unavailable.</p>}

        {data && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h1 className="text-2xl font-semibold tracking-tight">{data.workspace_name}</h1>
                <p className="text-sm text-muted-foreground">{data.channel_handle} • {data.agent_status}</p>
              </div>
              <Button onClick={runSimulatedCreate}>Simulate video creation</Button>
            </div>
            {simMessage && <Card className="px-4 py-3 text-sm text-primary">{simMessage}</Card>}

            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Card className="p-4"><div className="text-xs text-muted-foreground">Today's videos</div><div className="mt-1 text-2xl font-semibold">{data.today_generated}</div></Card>
              <Card className="p-4"><div className="text-xs text-muted-foreground">Published videos</div><div className="mt-1 text-2xl font-semibold">{data.published_count}</div></Card>
              <Card className="p-4"><div className="text-xs text-muted-foreground">Demo views (30d simulated)</div><div className="mt-1 text-2xl font-semibold">{data.channel_views_30d.toLocaleString()}</div></Card>
              <Card className="p-4"><div className="text-xs text-muted-foreground">Learning phase</div><div className="mt-1 text-2xl font-semibold capitalize">{data.learning_phase}</div></Card>
            </div>

            <div className="grid gap-6 lg:grid-cols-3">
              <Card className="p-5 lg:col-span-2">
                <h2 className="mb-4 text-sm font-semibold">Category performance (simulated)</h2>
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.categories}>
                      <XAxis dataKey="category" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar dataKey="median_views" fill="hsl(207 90% 56%)" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </Card>

              <Card className="p-5">
                <h2 className="mb-3 text-sm font-semibold">Daily schedule (IST)</h2>
                <div className="space-y-2 text-sm">
                  <div className="flex justify-between"><span className="text-muted-foreground">Generate 1</span><span>{data.schedule.generation_time_1}</span></div>
                  <div className="flex justify-between"><span className="text-muted-foreground">Publish 1</span><span>{data.schedule.publish_time_1}</span></div>
                  <div className="flex justify-between"><span className="text-muted-foreground">Generate 2</span><span>{data.schedule.generation_time_2}</span></div>
                  <div className="flex justify-between"><span className="text-muted-foreground">Publish 2</span><span>{data.schedule.publish_time_2}</span></div>
                  <div className="flex justify-between"><span className="text-muted-foreground">Analytics sync</span><span>{data.schedule.analytics_sync_time}</span></div>
                </div>
              </Card>
            </div>

            <Card className="p-5">
              <h2 className="mb-4 text-sm font-semibold">Example library & multi-part series</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                {data.videos.map((v: any) => (
                  <div key={v.id} className="rounded-md border border-border p-4">
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-sm font-medium">{v.title}</span>
                      <Badge variant={v.status === "PUBLISHED" ? "green" : "neutral"}>{formatStatusLabel(v.status)}</Badge>
                    </div>
                    <p className="mt-2 text-xs text-muted-foreground">
                      {formatDuration(v.duration_seconds)} • {v.views.toLocaleString()} simulated views
                      {v.part_number ? ` • Part ${v.part_number}/${v.total_parts}` : ""}
                    </p>
                  </div>
                ))}
              </div>
            </Card>
          </>
        )}
      </main>
    </div>
  );
}
