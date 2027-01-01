import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

export function SettingsPage({ onSignedOut }: { onSignedOut: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { data } = useQuery({
    queryKey: ["settings"],
    queryFn: () => apiFetch<any>("/api/settings"),
  });
  const [apiKey, setApiKey] = useState("");
  const [freeTier, setFreeTier] = useState(true);
  const [msg, setMsg] = useState("");

  async function saveKey(e: FormEvent) {
    e.preventDefault();
    setMsg("");
    try {
      const res = await apiFetch<{ message: string }>("/api/settings/ai-provider", {
        method: "POST",
        body: JSON.stringify({ provider: "gemini", api_key: apiKey, free_tier_confirmed: freeTier, allow_paid_usage: false }),
      });
      setMsg(res.message);
      setApiKey("");
      qc.invalidateQueries({ queryKey: ["settings"] });
    } catch (err: any) {
      setMsg(err.message);
    }
  }

  async function connectYouTube() {
    setMsg("");
    try {
      const res = await apiFetch<{ authorization_url: string }>("/api/settings/youtube/connect", { method: "POST" });
      window.location.href = res.authorization_url;
    } catch (err: any) {
      setMsg(err.message);
    }
  }

  async function exportData() {
    const out = await apiFetch<any>("/api/settings/export");
    const blob = new Blob([JSON.stringify(out, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "shortspilot_workspace_export.json";
    a.click();
    URL.revokeObjectURL(url);
  }

  async function exportExcel() {
    const res = await fetch("/api/settings/export/xlsx", { credentials: "include" });
    if (!res.ok) {
      setMsg("Could not export Excel file.");
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "shortspilot_workspace_export.xlsx";
    a.click();
    URL.revokeObjectURL(url);
  }

  if (!data) return <p className="text-sm text-muted-foreground">Loading settings...</p>;

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
      {msg && <Card className="px-4 py-2.5 text-sm">{msg}</Card>}

      <Card className="space-y-2 p-5 text-sm">
        <h2 className="font-semibold">Account & workspace</h2>
        <p className="text-muted-foreground">{data.account.full_name} ({data.account.email}) • {data.workspace.name} • {data.workspace.timezone}</p>
      </Card>

      <Card className="space-y-3 p-5 text-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">YouTube connection</h2>
          <Badge variant={data.youtube.status === "connected" ? "green" : data.youtube.status === "expired" ? "amber" : "neutral"}>
            {data.youtube.status}
          </Badge>
        </div>
        {data.youtube.channel_title && <p className="text-xs text-muted-foreground">{data.youtube.channel_title} ({data.youtube.channel_handle})</p>}
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={connectYouTube} disabled={!data.youtube.configured}>
            {data.youtube.status === "expired" ? "Reconnect YouTube" : "Connect YouTube"}
          </Button>
          {data.youtube.status !== "disconnected" && (
            <Button size="sm" variant="ghost" onClick={async () => { await apiFetch("/api/settings/youtube/disconnect", { method: "POST" }); qc.invalidateQueries({ queryKey: ["settings"] }); }}>
              Disconnect
            </Button>
          )}
        </div>
        {!data.youtube.configured && (
          <p className="text-xs text-muted-foreground">
            Web OAuth client credentials are not configured on this server yet (set GOOGLE_OAUTH_CLIENT_ID & GOOGLE_OAUTH_CLIENT_SECRET).
          </p>
        )}
      </Card>

      <Card className="space-y-3 p-5 text-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">AI provider connection (Gemini BYOK)</h2>
          <Badge variant={data.ai_provider.status === "verified" ? "green" : "neutral"}>{data.ai_provider.status}</Badge>
        </div>
        {data.ai_provider.key_hint && <p className="text-xs text-muted-foreground">Saved key: {data.ai_provider.key_hint}</p>}
        <form onSubmit={saveKey} className="space-y-3">
          <Input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder="Rotate or add Gemini API key" />
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            <input type="checkbox" checked={freeTier} onChange={(e) => setFreeTier(e.target.checked)} />
            Confirm billing-disabled free-tier project (strict zero-budget mode)
          </label>
          <div className="flex gap-2">
            <Button size="sm" type="submit" disabled={apiKey.length < 15}>Verify & save</Button>
            {data.ai_provider.key_hint && (
              <Button size="sm" variant="ghost" type="button" onClick={async () => { await apiFetch("/api/settings/ai-provider", { method: "DELETE" }); qc.invalidateQueries({ queryKey: ["settings"] }); }}>
                Delete key
              </Button>
            )}
          </div>
        </form>
      </Card>

      <Card className="space-y-2 p-5 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-semibold">Plan, usage limits &amp; zero-budget guard</h2>
            <p className="mt-1 text-xs text-muted-foreground">
              Tier: <strong className="capitalize">{data.limits.entitlement_tier || "beta"}</strong> • Daily videos: {data.limits.daily_video_limit} • Text limit: {data.limits.max_llm_requests_per_day}/day • Voice limit: {data.limits.max_tts_requests_per_day}/day • Storage cap: {data.limits.max_storage_mb} MB • Paid API: {data.limits.allow_paid_api ? "Enabled" : "Blocked ($0)"}
            </p>
          </div>
          <Link to="/pricing"><Button size="sm" variant="outline">View plans &amp; upgrade</Button></Link>
        </div>
      </Card>

      <Card className="flex flex-wrap items-center justify-between gap-3 p-5 text-sm">
        <div>
          <h2 className="font-semibold">Data export & account deletion</h2>
          <p className="text-xs text-muted-foreground">Exports exclude all encrypted tokens and API keys.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => void exportExcel()}>Export Excel (.xlsx)</Button>
          <Button size="sm" variant="ghost" onClick={exportData}>Export JSON</Button>
          {data.workspace.mode !== "owner" && (
            <Button
              size="sm"
              variant="destructive"
              onClick={async () => {
                if (window.confirm("Permanently delete your account and workspace?")) {
                  await apiFetch("/api/settings/account", { method: "DELETE" });
                  onSignedOut();
                  navigate("/");
                }
              }}
            >
              Delete account
            </Button>
          )}
        </div>
      </Card>
    </div>
  );
}
