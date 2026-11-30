import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

const WOOD_SLAT_BG =
  "https://slats.co/cdn/shop/collections/wood-slat-acoustic-panels-394065.jpg?v=1782954344&width=2048";

const STEPS = ["01", "02", "03", "04"] as const;
export type FrameStep = (typeof STEPS)[number];

type ArchitecturalFrameProps = {
  step: FrameStep;
  railLabel: string;
  children: ReactNode;
  className?: string;
};

export default function ArchitecturalFrame({
  step,
  railLabel,
  children,
  className,
}: ArchitecturalFrameProps) {
  return (
    <div className="flex min-h-[calc(100vh-4.5rem)] w-full bg-canvas">
      {/* Left Architectural Wood-Slat Rail (left-of-center slice) */}
      <aside
        aria-hidden="true"
        className="relative hidden w-28 shrink-0 flex-col items-center justify-between overflow-hidden border-r border-ink/60 py-10 lg:flex"
        style={{
          backgroundImage: `url('${WOOD_SLAT_BG}')`,
          backgroundSize: "cover",
          backgroundPosition: "calc(50% + 56px) center",
        }}
      >
        <div className="pointer-events-none absolute inset-0 bg-ink/35" />

        {/* Top accent mark + step number */}
        <div className="relative z-10 flex flex-col items-center gap-3">
          <span className="h-3 w-3 bg-accent" />
          <span className="text-xs font-black tracking-[0.22em] text-white drop-shadow-sm">
            {step}
          </span>
        </div>

        {/* Center rotated step label */}
        <span className="relative z-10 select-none text-[11px] font-black uppercase tracking-[0.3em] text-white drop-shadow-sm [writing-mode:vertical-rl] rotate-180">
          LIKEHOME · {railLabel} · {step}
        </span>

        {/* Bottom 4-step indicator squares */}
        <div className="relative z-10 flex flex-col items-center gap-2.5">
          {STEPS.map((s) => (
            <span
              key={s}
              className={cn(
                "h-2 w-2 transition-colors",
                s === step ? "bg-accent" : "bg-white/45"
              )}
            />
          ))}
        </div>
      </aside>

      {/* Main Content Area */}
      <div className={cn("min-w-0 flex-1", className)}>
        <div className="mx-auto max-w-6xl">{children}</div>
      </div>

      {/* Right Architectural Wood-Slat Rail (right-of-center slice) */}
      <aside
        aria-hidden="true"
        className="relative hidden w-28 shrink-0 flex-col items-center justify-between overflow-hidden border-l border-ink/60 py-10 lg:flex"
        style={{
          backgroundImage: `url('${WOOD_SLAT_BG}')`,
          backgroundSize: "cover",
          backgroundPosition: "calc(50% - 56px) center",
        }}
      >
        <div className="pointer-events-none absolute inset-0 bg-ink/35" />

        {/* Top architectural hairline */}
        <div className="relative z-10 flex flex-col items-center gap-3">
          <span className="h-3 w-3 bg-ink/70" />
          <span className="h-8 w-px bg-white/60" />
        </div>

        {/* Center rotated brand label */}
        <span className="relative z-10 select-none text-[11px] font-black uppercase tracking-[0.3em] text-white drop-shadow-sm [writing-mode:vertical-rl]">
          BY SUITESPOT · CURATED STAYS
        </span>

        {/* Bottom architectural hairline */}
        <div className="relative z-10 flex flex-col items-center gap-3">
          <span className="h-8 w-px bg-white/60" />
          <span className="h-2.5 w-2.5 bg-white/75" />
        </div>
      </aside>
    </div>
  );
}