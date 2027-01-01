import { CalendarClock, Home, Library, LogOut, PlusSquare, Settings, Shield } from "lucide-react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { Logo, ThemeToggle } from "@/components/Brand";
import { StudioBackdrop } from "@/components/StudioBackdrop";
import { Button } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/utils";

const NAV_ITEMS = [
  { to: "/app", label: "Home", icon: Home, end: true },
  { to: "/app/create", label: "Create", icon: PlusSquare, end: false },
  { to: "/app/library", label: "Library", icon: Library, end: false },
  { to: "/app/schedule", label: "Schedule", icon: CalendarClock, end: false },
];

export function AppShell({
  userRole,
  workspaceName,
  onSignedOut,
}: {
  userRole: string;
  workspaceName: string;
  onSignedOut: () => void;
}) {
  const navigate = useNavigate();

  async function handleLogout() {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
    } catch {
      /* ignore */
    }
    onSignedOut();
    navigate("/");
  }

  return (
    <div className="relative min-h-screen bg-background text-foreground">
      <StudioBackdrop variant="subtle" />
      <header className="sticky top-0 z-30 border-b border-border/80 bg-background/80 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-4 px-4 sm:px-6">
          <div className="flex items-center gap-6">
            <NavLink to="/app" className="focus:outline-none">
              <Logo />
            </NavLink>
            {/* Strictly 4 primary navigation pages */}
            <nav className="hidden items-center gap-1 md:flex" aria-label="Primary">
              {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
                <NavLink
                  key={to}
                  to={to}
                  end={end}
                  className={({ isActive }) =>
                    cn(
                      "inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors",
                      isActive
                        ? "bg-foreground text-background"
                        : "text-muted-foreground hover:bg-muted/70 hover:text-foreground"
                    )
                  }
                >
                  <Icon className="h-4 w-4" />
                  {label}
                </NavLink>
              ))}
            </nav>
          </div>

          <div className="flex items-center gap-1.5">
            <span className="hidden max-w-[160px] truncate text-xs text-muted-foreground lg:inline">
              {workspaceName}
            </span>
            {userRole === "super_admin" && (
              <NavLink to="/admin" aria-label="Owner Admin">
                <Button variant="ghost" size="icon" title="Admin Console">
                  <Shield className="h-4 w-4" />
                </Button>
              </NavLink>
            )}
            <NavLink to="/app/settings" aria-label="Settings">
              <Button variant="ghost" size="icon" title="Settings">
                <Settings className="h-4 w-4" />
              </Button>
            </NavLink>
            <ThemeToggle />
            <Button variant="ghost" size="icon" aria-label="Sign out" title="Sign out" onClick={handleLogout}>
              <LogOut className="h-4 w-4" />
            </Button>
          </div>
        </div>
        {/* Mobile bottom-style top tabs */}
        <nav className="flex items-center justify-around border-t border-border px-2 py-1.5 md:hidden" aria-label="Mobile Primary">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium",
                  isActive ? "bg-foreground text-background" : "text-muted-foreground"
                )
              }
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </NavLink>
          ))}
        </nav>
      </header>

      <main className="relative z-10 mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
        <Outlet />
      </main>
    </div>
  );
}
