import { Moon, Play, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/primitives";

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2 font-semibold tracking-tight text-foreground">
      <span className="flex h-7 w-9 items-center justify-center rounded-lg bg-[#FF0033] text-white shadow-sm">
        <Play className="h-3.5 w-3.5 fill-current" />
      </span>
      {!compact && (
        <span className="inline-flex items-baseline gap-1.5 text-sm sm:text-base">
          <span>ShortsPilot</span>
          <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
            Studio
          </span>
        </span>
      )}
    </span>
  );
}

export function ThemeToggle() {
  const [dark, setDark] = useState<boolean>(() =>
    document.documentElement.classList.contains("dark")
  );
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
      onClick={() => setDark((d) => !d)}
    >
      {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
    </Button>
  );
}
