import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ExternalLink } from "lucide-react";
import { Logo } from "@/components/Brand";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

const STEPS = [
  "Welcome",
  "YouTube channel",
  "AI provider",
  "Preferences",
  "Schedule",
  "Activate",
];

export function OnboardingPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["onboarding"],
    queryFn: () => apiFetch<any>("/api/onboarding/status"),
  });
  const [step, setStep] = useState(1);
  const [apiKey, setApiKey] = useState("");
  const [freeConfirm, setFreeConfirm] = useState(true);
  const [msg, setMsg] = useState("");
  const [niche, setNiche] = useState("auto");
  const [language, setLanguage] = useState("hi");
  const [tz, setTz] = useState("Asia/Kolkata");

  async function saveGeminiKey() {
    setMsg("");
    try {
      const res = await apiFetch<{ verified: boolean; message: string }>("/api/settings/ai-provider", {
        method: "POST",
        body: JSON.stringify({ provider: "gemini", api_key: apiKey, free_tier_confirmed: freeConfirm, allow_paid_usage: false }),
      });
      setMsg(res.message);
      setApiKey("");
      qc.invalidateQueries({ queryKey: ["onboarding"] });
    } catch (err: any) {
      setMsg(err.message);
    }
  }

  async function startYoutubeOAuth() {
    try {
      const res = await apiFetch<{ authorization_url: string }>("/api/settings/youtube/connect", { method: "POST" });
      window.location.href = res.authorization_url;
    } catch (err: any) {
      setMsg(err.message);
    }
  }

  async function savePrefsAndNext() {
    await apiFetch("/api/onboarding/preferences", {
      method: "POST",
      body: JSON.stringify({ language, niche_preference: niche, content_style: "motivational_storytelling", timezone: tz }),
    });
    setStep(5);
  }

  async function activate() {
    await apiFetch("/api/onboarding/activate", { method: "POST" });
    qc.invalidateQueries({ queryKey: ["me"] });
    navigate("/app");
  }

  return (
    <div className="min-h-screen bg-background px-4 py-10">
      <div className="mx-auto max-w-2xl">
        <div className="mb-8 flex items-center justify-between">
          <Logo />
          <Badge variant="violet">Step {step} of 6</Badge>
        </div>
        <div className="mb-6 grid grid-cols-6 gap-1.5">
          {STEPS.map((label, i) => (
            <div key={label} className={`h-1.5 rounded-full ${i + 1 <= step ? "bg-primary" : "bg-muted"}`} />
          ))}
        </div>

        <Card className="p-6">
          {step === 1 && (
            <div className="space-y-4">
              <h1 className="text-xl font-semibold">Welcome to {data?.workspace_name || "ShortsPilot AI"}</h1>
              <p className="text-sm text-muted-foreground">
                This short setup connects your YouTube channel, your own Gemini API key, content preferences, and daily automation schedule. No terminal or code required.
              </p>
              <Button onClick={() => setStep(2)}>Continue</Button>
            </div>
          )}

          {step === 2 && (
            <div className="space-y-4">
              <h2 className="text-lg font-semibold">Connect your YouTube channel</h2>
              <p className="text-sm text-muted-foreground">
                We use official Google OAuth 2.0 to upload, schedule, and read public performance metrics for your own channel only.
              </p>
              {data?.youtube_connected ? (
                <div className="flex items-center gap-2 text-sm text-emerald-500">
                  <CheckCircle2 className="h-4 w-4" /> Connected: {data.youtube_channel}
                </div>
              ) : (
                <Button variant="outline" onClick={startYoutubeOAuth}>Connect YouTube</Button>
              )}
              {msg && <p className="text-xs text-muted-foreground">{msg}</p>}
              <div className="flex gap-2 pt-2">
                <Button variant="ghost" onClick={() => setStep(1)}>Back</Button>
                <Button onClick={() => setStep(3)}>{data?.youtube_connected ? "Next" : "Skip for now"}</Button>
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="space-y-4">
              <h2 className="text-lg font-semibold">Connect Gemini AI (Bring Your Own Key)</h2>
              <p className="text-sm text-muted-foreground">
                Your API key is encrypted on the backend and never shared across accounts. Check free-tier quotas inside{" "}
                <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary underline">
                  Google AI Studio <ExternalLink className="h-3 w-3" />
                </a>.
              </p>
              {data?.ai_connected && (
                <p className="text-xs text-emerald-500">Key verified ({data.ai_key_hint})</p>
              )}
              <Input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder="Paste your Gemini API key" />
              <label className="flex items-center gap-2 text-xs text-muted-foreground">
                <input type="checkbox" checked={freeConfirm} onChange={(e) => setFreeConfirm(e.target.checked)} />
                My Google AI Studio project uses the non-billing free tier.
              </label>
              <Button variant="outline" onClick={saveGeminiKey} disabled={apiKey.length < 15}>Verify & save key</Button>
              {msg && <p className="text-xs text-muted-foreground">{msg}</p>}
              <div className="flex gap-2 pt-2">
                <Button variant="ghost" onClick={() => setStep(2)}>Back</Button>
                <Button onClick={() => setStep(4)}>{data?.ai_connected ? "Next" : "Skip for now"}</Button>
              </div>
            </div>
          )}

          {step === 4 && (
            <div className="space-y-4">
              <h2 className="text-lg font-semibold">Language & content preferences</h2>
              <div>
                <label className="mb-1 block text-xs font-medium" htmlFor="onb-lang">Primary language</label>
                <select
                  id="onb-lang"
                  className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                >
                  <option value="hi">Hindi</option>
                  <option value="en">English</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium">Starting category strategy</label>
                <select
                  className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
                  value={niche}
                  onChange={(e) => setNiche(e.target.value)}
                >
                  <option value="auto">Automatic — rotate 12 categories and learn from views</option>
                  <option value="student_motivation">Student Motivation</option>
                  <option value="career_struggles">Career Struggles & Job Rejection</option>
                  <option value="discipline">Self-Discipline</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium">Timezone</label>
                <Input value={tz} onChange={(e) => setTz(e.target.value)} />
              </div>
              <div className="flex gap-2 pt-2">
                <Button variant="ghost" onClick={() => setStep(3)}>Back</Button>
                <Button onClick={savePrefsAndNext}>Next</Button>
              </div>
            </div>
          )}

          {step === 5 && (
            <div className="space-y-4">
              <h2 className="text-lg font-semibold">Default daily schedule</h2>
              <p className="text-sm text-muted-foreground">
                You can adjust times anytime inside Schedule. Review-before-publishing stays ON by default so nothing posts without your approval.
              </p>
              <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
                {[
                  ["Generate 1", "08:00 AM"],
                  ["Publish 1", "12:30 PM"],
                  ["Generate 2", "02:00 PM"],
                  ["Publish 2", "07:00 PM"],
                  ["Analytics sync", "10:00 PM"],
                  ["Daily limit", "2 videos"],
                ].map(([k, v]) => (
                  <div key={k} className="rounded-md border border-border bg-muted/40 p-3">
                    <div className="text-xs text-muted-foreground">{k}</div>
                    <div className="font-semibold">{v}</div>
                  </div>
                ))}
              </div>
              <div className="flex gap-2 pt-2">
                <Button variant="ghost" onClick={() => setStep(4)}>Back</Button>
                <Button onClick={() => setStep(6)}>Next</Button>
              </div>
            </div>
          )}

          {step === 6 && (
            <div className="space-y-4">
              <h2 className="text-lg font-semibold">Ready to activate</h2>
              <p className="text-sm text-muted-foreground">
                Your studio is configured with strict zero-budget guards and manual review before publishing.
              </p>
              <div className="flex gap-2 pt-2">
                <Button variant="ghost" onClick={() => setStep(5)}>Back</Button>
                <Button onClick={activate}>Activate AI Studio</Button>
              </div>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
