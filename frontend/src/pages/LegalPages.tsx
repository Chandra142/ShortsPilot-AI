import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { Logo, ThemeToggle } from "@/components/Brand";
import { Button, Card, Input, Textarea } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

function LegalShell({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b border-border">
        <div className="mx-auto flex h-14 max-w-4xl items-center justify-between px-4">
          <Link to="/"><Logo /></Link>
          <ThemeToggle />
        </div>
      </header>
      <main className="mx-auto max-w-3xl space-y-4 px-4 py-12">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {children}
      </main>
    </div>
  );
}

export function PrivacyPage() {
  return (
    <LegalShell title="Privacy Policy (Template — Legal Review Recommended)">
      <Card className="space-y-3 p-6 text-sm text-muted-foreground">
        <p>ShortsPilot AI stores only workspace account data, encrypted user-supplied AI credentials, encrypted YouTube OAuth tokens (when connected), generated video metadata, and officially retrieved YouTube analytics.</p>
        <p>Customer OAuth tokens and AI API keys are isolated per workspace and never shared across users or exposed in browser storage. Users may disconnect YouTube, delete API keys, export workspace records, or delete their account at any time.</p>
        <p>Use of Google APIs complies with Google API Services User Data Policy, including Limited Use requirements.</p>
      </Card>
    </LegalShell>
  );
}

export function TermsPage() {
  return (
    <LegalShell title="Terms of Use (Template — Legal Review Recommended)">
      <Card className="space-y-3 p-6 text-sm text-muted-foreground">
        <p>ShortsPilot AI provides tools for generating original short-form videos, attribution metadata, and channel management workflows. Users are responsible for complying with YouTube Terms of Service, Gemini terms, Wikimedia Commons license obligations, and local law.</p>
        <p>ShortsPilot AI makes no guarantee of audience growth, views, monetization eligibility, or commercial income.</p>
      </Card>
    </LegalShell>
  );
}

export function ContactSalesPage() {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [company, setCompany] = useState("");
  const [message, setMessage] = useState("");
  const [sent, setSent] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    const res = await apiFetch<{ message: string }>("/api/contact-sales", {
      method: "POST",
      body: JSON.stringify({ name, email, company, message }),
    });
    setSent(res.message);
    setName("");
    setEmail("");
    setCompany("");
    setMessage("");
  }

  return (
    <LegalShell title="Contact sales & beta access">
      <Card className="p-6">
        <p className="mb-4 text-sm text-muted-foreground">
          Interested in invite-only access, self-hosted deployment, or licensing ShortsPilot AI? Submit a message below.
        </p>
        <form onSubmit={submit} className="space-y-3">
          <Input placeholder="Full name" required value={name} onChange={(e) => setName(e.target.value)} />
          <Input type="email" placeholder="Work or personal email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          <Input placeholder="Company or channel (optional)" value={company} onChange={(e) => setCompany(e.target.value)} />
          <Textarea placeholder="Tell us about your use case..." required minLength={10} value={message} onChange={(e) => setMessage(e.target.value)} />
          <Button type="submit">Send inquiry</Button>
          {sent && <p className="text-sm text-emerald-500">{sent}</p>}
        </form>
      </Card>
    </LegalShell>
  );
}
