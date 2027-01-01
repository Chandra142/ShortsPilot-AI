import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, BarChart3, CalendarClock, Check, CheckCircle2, Layers, ShieldCheck, Sparkles, Video } from "lucide-react";
import { Link } from "react-router-dom";
import { Logo, ThemeToggle } from "@/components/Brand";
import { StudioBackdrop } from "@/components/StudioBackdrop";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

const BENEFITS = [
  {
    icon: Sparkles,
    title: "Original AI scripting & voiceover",
    desc: "Generate original Hindi motivational Shorts using your connected cloud AI key with natural narration and synchronized captions.",
  },
  {
    icon: CalendarClock,
    title: "Reliable daily scheduling",
    desc: "Configure generation and publishing windows once. Approve drafts before upload and use YouTube server-side scheduling.",
  },
  {
    icon: BarChart3,
    title: "Evidence-based audience learning",
    desc: "Starts across diverse categories, measures real public performance snapshots, and shifts focus only when enough data exists.",
  },
  {
    icon: Layers,
    title: "Coherent multi-part stories",
    desc: "Plan standalone Shorts or 2–3 part story arcs with recap continuity and strict Episode 1 → 2 → 3 ordering.",
  },
];

const FAQS = [
  {
    q: "Do I need coding or terminal experience?",
    a: "No. Everything—from connecting your YouTube channel and AI key to reviewing drafts and scheduling posts—happens inside the web studio.",
  },
  {
    q: "Do you guarantee views, subscribers, or monetization?",
    a: "No. ShortsPilot AI automates original video creation, attribution, and disciplined experimentation. Audience growth depends on your content, niche, and viewer response.",
  },
  {
    q: "How are my API keys and YouTube tokens protected?",
    a: "Each workspace brings its own AI credentials stored encrypted on the backend and never exposed to browsers, logs, or other customers.",
  },
  {
    q: "Can I test the platform before connecting my channel?",
    a: "Yes. Open the sandboxed Demo Mode to explore clearly labeled simulated analytics, workflows, series queues, and schedules safely.",
  },
];

export function LandingPage() {
  const [cycle, setCycle] = useState<"monthly" | "yearly">("monthly");
  const [currency, setCurrency] = useState<"INR" | "USD">("INR");
  const { data: plansData } = useQuery({
    queryKey: ["plans"],
    queryFn: () => apiFetch<{ checkout_enabled: boolean; pricing_note: string; plans: any[] }>("/api/plans"),
  });

  return (
    <div className="relative min-h-screen bg-background text-foreground">
      <StudioBackdrop variant="hero" />
      <header className="sticky top-0 z-20 border-b border-border/80 bg-background/80 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Logo />
          <nav className="flex items-center gap-2 sm:gap-3">
            <Link to="/pricing" className="hidden text-sm text-muted-foreground hover:text-foreground sm:inline">
              Pricing
            </Link>
            <Link to="/demo" className="hidden text-sm text-muted-foreground hover:text-foreground sm:inline">
              Explore demo
            </Link>
            <Link to="/contact" className="hidden text-sm text-muted-foreground hover:text-foreground sm:inline">
              Contact sales
            </Link>
            <ThemeToggle />
            <Link to="/login">
              <Button variant="ghost" size="sm">Log in</Button>
            </Link>
            <Link to="/register">
              <Button size="sm">Get started</Button>
            </Link>
          </nav>
        </div>
      </header>

      <main className="relative z-10">
        {/* Hero */}
        <section className="mx-auto max-w-4xl px-4 pb-16 pt-20 text-center sm:px-6 sm:pt-24">
          <Badge variant="violet" className="mb-5">Invite-only beta • Cloud-first Shorts studio</Badge>
          <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">
            Create. Publish. Learn. Grow.
          </h1>
          <p className="mx-auto mt-5 max-w-2xl text-base leading-relaxed text-muted-foreground sm:text-lg">
            An autonomous AI content studio that creates original short-form videos,
            manages publishing schedules and learns from real audience behavior.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <Link to="/register">
              <Button size="lg">
                Get started <ArrowRight className="h-4 w-4" />
              </Button>
            </Link>
            <Link to="/demo">
              <Button size="lg" variant="outline">Explore demo</Button>
            </Link>
            <Link to="/contact">
              <Button size="lg" variant="ghost">Contact sales</Button>
            </Link>
          </div>
          <p className="mt-4 text-xs text-muted-foreground">
            Zero fabricated testimonials. Built for creators, operators, and independent self-hosted deployment.
          </p>
        </section>

        {/* Minimal YouTube Shorts studio preview card */}
        <section className="mx-auto max-w-5xl px-4 pb-16 sm:px-6">
          <Card className="overflow-hidden border-border/80 bg-card/85 p-5 backdrop-blur-md sm:p-6">
            <div className="mb-5 flex items-center justify-between border-b border-border pb-3">
              <div className="flex items-center gap-2 text-sm font-medium">
                <Video className="h-4 w-4 text-primary" />
                YouTube Shorts Studio Pipeline
              </div>
              <Badge variant="violet">9:16 Vertical • 24 FPS • HD</Badge>
            </div>
            <div className="grid items-center gap-5 md:grid-cols-[180px_1fr]">
              {/* Animated vertical 9:16 Shorts preview frame */}
              <div className="relative mx-auto flex aspect-[9/16] w-36 flex-col justify-between overflow-hidden rounded-xl border border-border bg-zinc-950 p-3 text-white shadow-lg sm:w-40">
                <img
                  src="/shorts-preview.jpg"
                  alt="Preview frame of a vertical AI Short"
                  decoding="async"
                  className="animate-shorts-zoom absolute inset-0 h-full w-full object-cover object-center opacity-90"
                />
                <div className="absolute inset-0 bg-gradient-to-b from-black/45 via-black/15 to-black/80" />
                <div className="relative z-10 flex items-center justify-between text-[10px] text-white/90">
                  <span className="rounded bg-[#FF0033] px-1.5 py-0.5 font-semibold text-white">Shorts</span>
                  <span className="rounded bg-black/45 px-1.5 py-0.5 backdrop-blur-sm">0:34</span>
                </div>
                <div className="relative z-10 my-auto flex flex-col items-center gap-2 text-center">
                  <span className="flex h-10 w-10 items-center justify-center rounded-full bg-[#FF0033]/90 text-white shadow-md backdrop-blur-sm">
                    <Video className="h-4 w-4" />
                  </span>
                  <span className="rounded bg-black/35 px-2 py-0.5 text-[11px] font-medium leading-tight text-white/95 backdrop-blur-[2px]">
                    Hook → Story → Captions
                  </span>
                </div>
                <div className="relative z-10 space-y-2">
                  <div className="rounded bg-black/55 px-2 py-1 text-center text-[10px] font-medium text-amber-300 backdrop-blur-sm">
                    Subtitles synced
                  </div>
                  <div className="h-1 w-full overflow-hidden rounded-full bg-white/25">
                    <div className="animate-shorts-progress h-full w-full bg-[#FF0033]" />
                  </div>
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {[
                  ["1. Script", "Hindi & English hook + takeaway"],
                  ["2. Narration", "Natural cloud voiceover"],
                  ["3. Visuals", "Licensed Wikimedia media"],
                  ["4. Edit", "Smooth zoom, pan & color grade"],
                  ["5. Quality check", "19-point FFprobe & sync audit"],
                  ["6. Schedule", "YouTube server-side publishAt"],
                ].map(([title, desc]) => (
                  <div key={title} className="rounded-lg border border-border bg-muted/40 p-3.5 text-left">
                    <div className="text-xs font-semibold text-foreground">{title}</div>
                    <div className="mt-1 text-[11px] text-muted-foreground">{desc}</div>
                  </div>
                ))}
              </div>
            </div>
          </Card>
        </section>

        {/* Benefits */}
        <section className="mx-auto max-w-6xl px-4 py-12 sm:px-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {BENEFITS.map(({ icon: Icon, title, desc }) => (
              <Card key={title} className="p-5">
                <Icon className="mb-3 h-5 w-5 text-primary" />
                <h2 className="text-sm font-semibold">{title}</h2>
                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{desc}</p>
              </Card>
            ))}
          </div>
        </section>

        {/* How it works */}
        <section className="mx-auto max-w-5xl px-4 py-12 sm:px-6">
          <h2 className="mb-6 text-center text-xl font-semibold tracking-tight">How it works</h2>
          <div className="grid gap-4 sm:grid-cols-3">
            {[
              { n: "01", t: "Connect safely", d: "Link your YouTube channel via official Google OAuth and add your own Gemini API key." },
              { n: "02", t: "Set your cadence", d: "Choose language, content categories, daily generation slots, and manual approval rules." },
              { n: "03", t: "Review & learn", d: "Preview drafts, schedule approved uploads, and let real public metrics guide future ideas." },
            ].map((item) => (
              <Card key={item.n} className="p-5">
                <span className="text-xs font-semibold text-primary">{item.n}</span>
                <h3 className="mt-1 text-sm font-semibold">{item.t}</h3>
                <p className="mt-2 text-sm text-muted-foreground">{item.d}</p>
              </Card>
            ))}
          </div>
        </section>

        {/* Plans & Pricing (front & center) */}
        <section id="plans" className="mx-auto max-w-6xl px-4 py-12 sm:px-6">
          <div className="mx-auto max-w-2xl text-center">
            <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Plans &amp; pricing</h2>
            <p className="mt-2 text-sm text-muted-foreground">
              Start free with your own Gemini API key, or request higher daily limits as your channel grows.
            </p>
            <div className="mt-5 flex flex-wrap items-center justify-center gap-3">
              <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setCycle("monthly")}
                  className={`rounded px-3 py-1 font-medium ${cycle === "monthly" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"}`}
                >
                  Monthly
                </button>
                <button
                  type="button"
                  onClick={() => setCycle("yearly")}
                  className={`rounded px-3 py-1 font-medium ${cycle === "yearly" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"}`}
                >
                  Yearly (2 months free)
                </button>
              </div>
              <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setCurrency("INR")}
                  className={`rounded px-2.5 py-1 font-medium ${currency === "INR" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"}`}
                >
                  INR
                </button>
                <button
                  type="button"
                  onClick={() => setCurrency("USD")}
                  className={`rounded px-2.5 py-1 font-medium ${currency === "USD" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"}`}
                >
                  USD
                </button>
              </div>
            </div>
          </div>

          <div className="mt-8 grid gap-5 lg:grid-cols-3">
            {(plansData?.plans || []).map((plan) => {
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
                      <h3 className="text-base font-semibold">{plan.name}</h3>
                      {plan.highlighted && <Badge variant="violet">Recommended</Badge>}
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">{plan.tagline}</p>
                    <div className="mt-5 flex items-baseline gap-1">
                      <span className="text-3xl font-semibold tracking-tight">
                        {amount === 0 ? "Free" : `${symbol}${amount.toLocaleString()}`}
                      </span>
                      {amount > 0 && <span className="text-xs text-muted-foreground">{unit}</span>}
                    </div>
                    <ul className="mt-5 space-y-2 text-sm">
                      {plan.features.map((feat: string) => (
                        <li key={feat} className="flex items-start gap-2">
                          <Check className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
                          <span className="text-muted-foreground">{feat}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                  <Link to="/pricing" className="mt-6 block">
                    <Button className="w-full" variant={plan.highlighted ? "default" : "outline"}>
                      {amount === 0 ? "Get started free" : `Choose ${plan.name}`}
                    </Button>
                  </Link>
                </Card>
              );
            })}
          </div>
          {plansData?.pricing_note && !plansData.checkout_enabled && (
            <p className="mt-4 text-center text-xs text-muted-foreground">
              {plansData.pricing_note}
            </p>
          )}
        </section>

        {/* Core safety & compliance points */}
        <section className="mx-auto max-w-4xl px-4 py-12 sm:px-6">
          <Card className="p-6">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <ShieldCheck className="h-5 w-5 text-primary" />
              Built with safety and tenant isolation
            </div>
            <div className="mt-4 grid gap-2.5 text-sm text-muted-foreground sm:grid-cols-2">
              {[
                "Workspace-isolated PostgreSQL architecture",
                "Argon2id passwords & HttpOnly CSRF-safe cookies",
                "Encrypted BYOK AI credentials & masked UI display",
                "Automatic copyright attribution & license checks",
                "Approval-gated publishing by default",
                "Independent Docker deployment for buyers",
              ].map((line) => (
                <div key={line} className="flex items-center gap-2">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-primary" />
                  {line}
                </div>
              ))}
            </div>
          </Card>
        </section>

        {/* FAQ */}
        <section className="mx-auto max-w-4xl px-4 py-12 sm:px-6">
          <h2 className="mb-6 text-center text-xl font-semibold tracking-tight">Frequently asked questions</h2>
          <div className="space-y-3">
            {FAQS.map((f) => (
              <Card key={f.q} className="p-5">
                <h3 className="text-sm font-semibold">{f.q}</h3>
                <p className="mt-1.5 text-sm text-muted-foreground">{f.a}</p>
              </Card>
            ))}
          </div>
        </section>
      </main>

      <footer className="mt-12 border-t border-border">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-4 py-8 text-xs text-muted-foreground sm:flex-row sm:px-6">
          <span>ShortsPilot AI — Create. Publish. Learn. Grow.</span>
          <div className="flex flex-wrap items-center gap-4">
            <Link to="/pricing" className="hover:text-foreground">Pricing</Link>
            <Link to="/demo" className="hover:text-foreground">Demo</Link>
            <Link to="/contact" className="hover:text-foreground">Contact sales</Link>
            <Link to="/privacy" className="hover:text-foreground">Privacy Policy</Link>
            <Link to="/terms" className="hover:text-foreground">Terms of Use</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
