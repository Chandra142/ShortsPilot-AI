import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Logo, ThemeToggle } from "@/components/Brand";
import { StudioBackdrop } from "@/components/StudioBackdrop";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

export function LoginPage({ onAuthenticated }: { onAuthenticated: () => void }) {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await apiFetch<{ workspace: { onboarding_completed: boolean } }>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      onAuthenticated();
      navigate(res.workspace.onboarding_completed ? "/app" : "/onboarding");
    } catch (err: any) {
      setError(err.message || "Could not sign in.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center bg-background px-4 py-12">
      <StudioBackdrop variant="hero" />
      <div className="relative z-10 mb-6 flex w-full max-w-sm items-center justify-between">
        <Link to="/"><Logo /></Link>
        <ThemeToggle />
      </div>
      <Card className="relative z-10 w-full max-w-sm bg-card/90 p-6 backdrop-blur-md">
        <h1 className="text-lg font-semibold">Sign in</h1>
        <p className="mt-1 text-sm text-muted-foreground">Access your ShortsPilot AI workspace.</p>
        <form onSubmit={submit} className="mt-5 space-y-4">
          <div>
            <label className="mb-1 block text-xs font-medium" htmlFor="login-email">Email</label>
            <Input id="login-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium" htmlFor="login-pw">Password</label>
            <Input id="login-pw" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} placeholder="••••••••••••" />
          </div>
          {error && <p className="rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-600 dark:text-rose-400">{error}</p>}
          <Button type="submit" className="w-full" disabled={loading}>
            {loading ? "Signing in..." : "Sign in"}
          </Button>
        </form>
        <div className="mt-4 flex items-center justify-between text-xs text-muted-foreground">
          <Link to="/register" className="hover:text-foreground">Create account</Link>
          <Link to="/demo" className="hover:text-foreground">Explore demo</Link>
        </div>
      </Card>
    </div>
  );
}

export function RegisterPage({ onAuthenticated }: { onAuthenticated: () => void }) {
  const navigate = useNavigate();
  const { data: cfg } = useQuery({
    queryKey: ["auth-config"],
    queryFn: () => apiFetch<{ public_registration_enabled: boolean; invite_only_mode: boolean }>("/api/auth/config"),
  });
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [password, setPassword] = useState("");
  const [inviteToken, setInviteToken] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const inviteRequired = !cfg?.public_registration_enabled;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      await apiFetch("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          full_name: fullName,
          email,
          workspace_name: workspaceName,
          password,
          invite_token: inviteToken || undefined,
        }),
      });
      onAuthenticated();
      navigate("/onboarding");
    } catch (err: any) {
      setError(err.message || "Could not create account.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center bg-background px-4 py-12">
      <StudioBackdrop variant="hero" />
      <div className="relative z-10 mb-6 flex w-full max-w-sm items-center justify-between">
        <Link to="/"><Logo /></Link>
        <ThemeToggle />
      </div>
      <Card className="relative z-10 w-full max-w-sm bg-card/90 p-6 backdrop-blur-md">
        <div className="flex items-center justify-between">
          <h1 className="text-lg font-semibold">Create workspace</h1>
          {inviteRequired && <Badge variant="amber">Invite-only beta</Badge>}
        </div>
        <p className="mt-1 text-sm text-muted-foreground">Set up your isolated Shorts studio.</p>
        <form onSubmit={submit} className="mt-5 space-y-3.5">
          <div>
            <label className="mb-1 block text-xs font-medium" htmlFor="reg-name">Full name</label>
            <Input id="reg-name" required value={fullName} onChange={(e) => setFullName(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium" htmlFor="reg-ws">Workspace name</label>
            <Input id="reg-ws" required value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} placeholder="My Shorts Studio" />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium" htmlFor="reg-email">Email</label>
            <Input id="reg-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium" htmlFor="reg-pw">Password (min 10 chars)</label>
            <Input id="reg-pw" type="password" required minLength={10} value={password} onChange={(e) => setPassword(e.target.value)} />
          </div>
          {inviteRequired && (
            <div>
              <label className="mb-1 block text-xs font-medium" htmlFor="reg-inv">Invitation token</label>
              <Input id="reg-inv" required value={inviteToken} onChange={(e) => setInviteToken(e.target.value)} placeholder="Paste your invite code" />
            </div>
          )}
          {error && <p className="rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-600 dark:text-rose-400">{error}</p>}
          <Button type="submit" className="w-full" disabled={loading}>
            {loading ? "Creating..." : "Create workspace"}
          </Button>
        </form>
        <div className="mt-4 flex items-center justify-between text-xs text-muted-foreground">
          <Link to="/login" className="hover:text-foreground">Already have an account?</Link>
          <Link to="/contact" className="hover:text-foreground">Request invite</Link>
        </div>
      </Card>
    </div>
  );
}
