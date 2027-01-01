import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { Logo, ThemeToggle } from "@/components/Brand";
import { StudioBackdrop } from "@/components/StudioBackdrop";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

export function PricingPage() {
  const navigate = useNavigate();
  const [cycle, setCycle] = useState<"monthly" | "yearly">("monthly");
  const [currency, setCurrency] = useState<"INR" | "USD">("INR");
  const [notice, setNotice] = useState("");
  const [submittingId, setSubmittingId] = useState<string | null>(null);

  const { data } = useQuery({
    queryKey: ["plans"],
    queryFn: () => apiFetch<{ checkout_enabled: boolean; pricing_note: string; plans: any[] }>("/api/plans"),
  });

  const { data: me } = useQuery({
    queryKey: ["me"],
    queryFn: () => apiFetch<any>("/api/auth/me"),
    retry: false,
  });

  async function selectPlan(planId: string) {
    setNotice("");
    if (!me) {
      navigate(planId === "starter" ? "/register" : "/contact");
      return;
    }
    setSubmittingId(planId);
    try {
      const res = await apiFetch<{ message: string }>("/api/plans/request", {
        method: "POST",
        body: JSON.stringify({ plan_id: planId, billing_cycle: cycle }),
      });
      setNotice(res.message);
    } catch (err: any) {
      setNotice(err?.message || "Could not submit upgrade request.");
    } finally {
      setSubmittingId(null);
    }
  }

  return (
    <div className="relative min-h-screen bg-background text-foreground">
      <StudioBackdrop variant="subtle" />
      <header className="sticky top-0 z-20 border-b border-border/80 bg-background/80 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link to={me ? "/app" : "/"}><Logo /></Link>
          <div className="flex items-center gap-2 sm:gap-3">
            <Link to="/demo" className="hidden text-sm text-muted-foreground hover:text-foreground sm:inline">Demo</Link>
            <ThemeToggle />
            {me ? (
              <Link to="/app"><Button size="sm" variant="outline">Back to Studio</Button></Link>
            ) : (
              <>
                <Link to="/login"><Button size="sm" variant="ghost">Log in</Button></Link>
                <Link to="/register"><Button size="sm">Get started</Button></Link>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="relative z-10 mx-auto max-w-6xl px-4 py-14 sm:px-6">
        <div className="mx-auto max-w-2xl text-center">
          <Badge variant="violet" className="mb-4">Simple workspace plans</Badge>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
            Choose the pace for your channel
          </h1>
          <p className="mt-3 text-sm text-muted-foreground sm:text-base">
            Every plan uses Bring Your Own Gemini API key so your quota and costs stay completely isolated.
          </p>

          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setCycle("monthly")}
                className={`rounded px-3 py-1.5 font-medium transition-colors ${cycle === "monthly" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"}`}
              >
                Monthly
              </button>
              <button
                type="button"
                onClick={() => setCycle("yearly")}
                className={`rounded px-3 py-1.5 font-medium transition-colors ${cycle === "yearly" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"}`}
              >
                Yearly (2 months free)
              </button>
            </div>
            <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setCurrency("INR")}
                className={`rounded px-2.5 py-1.5 font-medium ${currency === "INR" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"}`}
              >
                INR
              </button>
              <button
                type="button"
                onClick={() => setCurrency("USD")}
                className={`rounded px-2.5 py-1.5 font-medium ${currency === "USD" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"}`}
              >
                USD
              </button>
            </div>
          </div>
        </div>

        {data?.pricing_note && !data.checkout_enabled && (
          <Card className="mx-auto mt-6 max-w-3xl border-amber-500/30 bg-amber-500/5 px-4 py-2.5 text-center text-xs text-amber-700 dark:text-amber-300">
            {data.pricing_note}
          </Card>
        )}

        {notice && (
          <Card className="mx-auto mt-5 max-w-3xl border-emerald-500/30 bg-emerald-500/5 px-4 py-3 text-center text-sm text-emerald-700 dark:text-emerald-300">
            {notice}
          </Card>
        )}

        <div className="mt-10 grid gap-5 lg:grid-cols-3">
          {(data?.plans || []).map((plan) => {
            const amount = currency === "INR"
              ? (cycle === "monthly" ? plan.monthly_inr : plan.yearly_inr)
              : (cycle === "monthly" ? plan.monthly_usd : plan.yearly_usd);
            const symbol = currency === "INR" ? "₹" : "$";
            const unit = cycle === "monthly" ? "/mo" : "/yr";
            return (
              <Card
                key={plan.id}
                className={`flex flex-col justify-between p-6 ${plan.highlighted ? "border-primary ring-1 ring-primary/40" : ""}`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-lg font-semibold">{plan.name}</h2>
                    {plan.highlighted && <Badge variant="violet">Recommended</Badge>}
                  </div>
                  <p className="mt-1.5 text-sm text-muted-foreground">{plan.tagline}</p>

                  <div className="mt-6 flex items-baseline gap-1">
                    <span className="text-3xl font-semibold tracking-tight">
                      {amount === 0 ? "Free" : `${symbol}${amount.toLocaleString()}`}
                    </span>
                    {amount > 0 && <span className="text-sm text-muted-foreground">{unit}</span>}
                  </div>

                  <ul className="mt-6 space-y-2.5 text-sm">
                    {plan.features.map((feat: string) => (
                      <li key={feat} className="flex items-start gap-2">
                        <Check className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
                        <span className="text-muted-foreground">{feat}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <Button
                  className="mt-8 w-full"
                  variant={plan.highlighted ? "default" : "outline"}
                  disabled={submittingId === plan.id}
                  onClick={() => void selectPlan(plan.id)}
                >
                  {me
                    ? (submittingId === plan.id ? "Sending request..." : (amount === 0 ? "Request Starter" : `Request ${plan.name}`))
                    : (amount === 0 ? "Get started free" : `Choose ${plan.name}`)}
                </Button>
              </Card>
            );
          })}
        </div>

        <p className="mx-auto mt-10 max-w-2xl text-center text-xs text-muted-foreground">
          Plans do not guarantee YouTube views, subscribers, or monetization eligibility.
          Need custom limits or self-hosted commercial licensing?{" "}
          <Link to="/contact" className="text-primary underline">Contact sales</Link>.
        </p>
      </main>
    </div>
  );
}
