import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Logo, ThemeToggle } from "@/components/Brand";
import { Badge, Button, Card, Input, Switch } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

export function AdminPage() {
  const qc = useQueryClient();
  const [inviteEmail, setInviteEmail] = useState("");
  const [createdToken, setCreatedToken] = useState("");
  const { data, error } = useQuery({
    queryKey: ["admin-overview"],
    queryFn: () => apiFetch<any>("/api/admin/overview"),
  });

  async function toggleFlag(key: string, val: boolean) {
    await apiFetch("/api/admin/flags", { method: "PATCH", body: JSON.stringify({ [key]: val }) });
    qc.invalidateQueries({ queryKey: ["admin-overview"] });
  }

  async function sendInvite(e: FormEvent) {
    e.preventDefault();
    const res = await apiFetch<{ invite_token: string }>("/api/admin/invites", {
      method: "POST",
      body: JSON.stringify({ email: inviteEmail, expires_days: 7 }),
    });
    setCreatedToken(res.invite_token);
    setInviteEmail("");
  }

  if (error) {
    return <div className="p-8 text-sm text-rose-500">Administrator access required.</div>;
  }
  if (!data) return <div className="p-8 text-sm text-muted-foreground">Loading admin console...</div>;

  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b border-border">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
          <div className="flex items-center gap-3">
            <Link to="/app"><Logo /></Link>
            <Badge variant="violet">Owner Admin</Badge>
          </div>
          <div className="flex items-center gap-2">
            <Link to="/app"><Button size="sm" variant="outline">Back to Studio</Button></Link>
            <ThemeToggle />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8">
        <div className="grid gap-4 sm:grid-cols-3">
          <Card className="p-4"><div className="text-xs text-muted-foreground">RAM available</div><div className="mt-1 text-xl font-semibold">{data.resources.ram_available_mb} / {data.resources.ram_total_mb} MB</div></Card>
          <Card className="p-4"><div className="text-xs text-muted-foreground">Disk free</div><div className="mt-1 text-xl font-semibold">{data.resources.disk_free_gb} GB</div></Card>
          <Card className="p-4"><div className="text-xs text-muted-foreground">Active jobs</div><div className="mt-1 text-xl font-semibold">{data.active_jobs.length}</div></Card>
        </div>

        <Card className="space-y-3 p-5">
          <h2 className="text-sm font-semibold">Global controls</h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-sm">
            {[
              ["public_registration_enabled", "Public registration"],
              ["demo_mode_enabled", "Demo mode"],
              ["global_automation_paused", "Pause all automation"],
              ["emergency_publishing_stop", "Emergency publish stop"],
            ].map(([k, lbl]) => (
              <div key={k} className="flex items-center justify-between rounded-md border border-border p-3">
                <span>{lbl}</span>
                <Switch checked={Boolean(data.flags[k])} onCheckedChange={(v) => toggleFlag(k, v)} label={lbl} />
              </div>
            ))}
          </div>
        </Card>

        <Card className="space-y-3 p-5">
          <h2 className="text-sm font-semibold">Invite beta customer</h2>
          <form onSubmit={sendInvite} className="flex flex-wrap gap-2">
            <Input type="email" required placeholder="customer@example.com" value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)} className="max-w-sm" />
            <Button type="submit">Generate invite token</Button>
          </form>
          {createdToken && (
            <p className="rounded-md bg-muted px-3 py-2 font-mono text-xs">
              Invite token (share securely once): {createdToken}
            </p>
          )}
        </Card>

        <Card className="p-5">
          <h2 className="mb-3 text-sm font-semibold">Workspaces</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-muted-foreground">
                <tr>
                  <th className="py-2 pr-4">Name</th>
                  <th className="py-2 pr-4">Mode</th>
                  <th className="py-2 pr-4">Plan</th>
                  <th className="py-2 pr-4">Videos</th>
                  <th className="py-2 pr-4">Daily limit</th>
                  <th className="py-2 pr-4">Status</th>
                </tr>
              </thead>
              <tbody>
                {data.workspaces.map((ws: any) => (
                  <tr key={ws.id} className="border-b border-border/50">
                    <td className="py-2 pr-4 font-medium">{ws.name}</td>
                    <td className="py-2 pr-4">{ws.mode}</td>
                    <td className="py-2 pr-4">
                      <select
                        aria-label={`Plan tier for ${ws.name}`}
                        className="h-7 rounded border border-border bg-background px-2 text-xs"
                        value={ws.entitlement_tier || "beta"}
                        onChange={async (e) => {
                          await apiFetch(`/api/plans/admin/apply/${ws.id}`, {
                            method: "POST",
                            body: JSON.stringify({ plan_id: e.target.value }),
                          });
                          qc.invalidateQueries({ queryKey: ["admin-overview"] });
                        }}
                      >
                        <option value="beta">beta</option>
                        <option value="starter">starter</option>
                        <option value="pro">pro</option>
                        <option value="agency">agency</option>
                      </select>
                    </td>
                    <td className="py-2 pr-4">{ws.video_count}</td>
                    <td className="py-2 pr-4">{ws.daily_video_limit}</td>
                    <td className="py-2 pr-4">
                      {ws.mode !== "owner" && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={async () => {
                            await apiFetch(`/api/admin/workspaces/${ws.id}`, {
                              method: "PATCH",
                              body: JSON.stringify({ is_suspended: !ws.is_suspended }),
                            });
                            qc.invalidateQueries({ queryKey: ["admin-overview"] });
                          }}
                        >
                          {ws.is_suspended ? "Unsuspend" : "Suspend"}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </main>
    </div>
  );
}
