import { cn } from "@/lib/utils";

const EQ_BARS = [0.45, 0.9, 0.6, 1, 0.5, 0.85, 0.4, 0.95, 0.65, 0.8, 0.48, 0.72, 0.55, 0.92, 0.42];

const FLOAT_CARDS = [
  {
    className: "left-[4%] top-[18%] hidden lg:block",
    rot: "-8deg",
    delay: "0s",
    duration: "12s",
    label: "0:34",
  },
  {
    className: "right-[5%] top-[24%] hidden lg:block",
    rot: "7deg",
    delay: "-4s",
    duration: "14s",
    label: "0:41",
  },
  {
    className: "right-[11%] bottom-[16%] hidden xl:block",
    rot: "-5deg",
    delay: "-7s",
    duration: "13s",
    label: "9:16",
  },
];

export function StudioBackdrop({
  variant = "hero",
}: {
  variant?: "hero" | "subtle";
}) {
  const isHero = variant === "hero";

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 overflow-hidden select-none"
    >
      {/* Generated studio backdrop photograph with gentle Ken Burns drift */}
      <img
        src="/studio-backdrop.jpg"
        alt=""
        decoding="async"
        className={cn(
          "animate-studio-pan absolute inset-0 h-full w-full object-cover object-center",
          isHero
            ? "opacity-[0.14] dark:opacity-[0.38]"
            : "opacity-[0.04] dark:opacity-[0.12]"
        )}
      />

      {/* Matte theme scrim so text and cards stay effortlessly readable */}
      <div
        className={cn(
          "absolute inset-0",
          isHero
            ? "bg-gradient-to-b from-background/80 via-background/70 to-background dark:from-background/55 dark:via-background/65 dark:to-background"
            : "bg-background/85 dark:bg-background/82"
        )}
      />

      {/* Soft Studio blue ambient light orbs (no harsh red) */}
      <div
        className={cn(
          "animate-studio-orb absolute -left-24 top-[-10%] h-[420px] w-[420px] rounded-full bg-primary/20 blur-[120px]",
          isHero ? "opacity-55 dark:opacity-70" : "opacity-20 dark:opacity-25"
        )}
      />
      <div
        className={cn(
          "animate-studio-orb absolute -right-24 top-[22%] h-[360px] w-[360px] rounded-full bg-sky-400/15 blur-[130px]",
          isHero ? "opacity-45 dark:opacity-60" : "opacity-15 dark:opacity-20"
        )}
        style={{ animationDelay: "-8s" }}
      />

      {/* Faint editorial grid */}
      <div
        className={cn(
          "absolute inset-0 [background-image:linear-gradient(to_right,hsl(var(--border)/0.35)_1px,transparent_1px),linear-gradient(to_bottom,hsl(var(--border)/0.35)_1px,transparent_1px)] [background-size:64px_64px]",
          isHero
            ? "opacity-25 [mask-image:radial-gradient(ellipse_at_center,black_30%,transparent_78%)] dark:opacity-20"
            : "opacity-10 [mask-image:radial-gradient(ellipse_at_top,black_15%,transparent_75%)]"
        )}
      />

      {/* Hero-only floating 9:16 Shorts reel ghosts & subtle audio equalizer */}
      {isHero && (
        <>
          {FLOAT_CARDS.map((card) => (
            <div
              key={card.label + card.rot}
              className={cn(
                "animate-studio-float absolute aspect-[9/16] w-24 rounded-xl border border-border/50 bg-card/35 p-2 shadow-lg backdrop-blur-[2px] dark:border-white/10 dark:bg-white/[0.03]",
                card.className
              )}
              style={
                {
                  "--reel-rot": card.rot,
                  animationDelay: card.delay,
                  animationDuration: card.duration,
                } as React.CSSProperties
              }
            >
              <div className="flex items-center justify-between text-[9px] text-muted-foreground/70">
                <span className="h-1.5 w-6 rounded-full bg-primary/40" />
                <span>{card.label}</span>
              </div>
              <div className="mt-auto flex h-[78%] flex-col justify-end gap-1.5">
                <div className="h-1.5 w-4/5 rounded-full bg-foreground/10" />
                <div className="h-1.5 w-3/5 rounded-full bg-primary/25" />
              </div>
            </div>
          ))}

          {/* Subtle drifting bottom waveform bar */}
          <div className="absolute bottom-6 left-1/2 hidden -translate-x-1/2 items-end gap-1.5 opacity-25 dark:opacity-35 sm:flex">
            {EQ_BARS.map((h, i) => (
              <span
                key={i}
                className="animate-studio-eq block w-1 rounded-full bg-primary/70"
                style={{
                  height: `${Math.round(h * 30)}px`,
                  animationDelay: `${(i * 0.14).toFixed(2)}s`,
                  animationDuration: `${(1.15 + (i % 4) * 0.25).toFixed(2)}s`,
                }}
              />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
