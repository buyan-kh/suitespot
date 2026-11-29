"use client";

import { useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import { authFetch } from "@/lib/auth";
import { cn } from "@/lib/utils";

// Task 7.1.3 - show the points earned on the booking confirmation (US7.1).


export function pointsFor(total: number): number {
  return Number.isFinite(total) && total > 0 ? Math.floor(total) : 0;
}

export default function PointsEarned({ total, className }: { total: number; className?: string }) {
  const earned = pointsFor(total);
  const [balance, setBalance] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    authFetch("/users/me/points")
      .then((res) => (res.ok ? res.json() : null))
      .then((body) => {
        if (active && typeof body?.points === "number") setBalance(body.points);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  if (earned === 0) return null;

  return (
    <div className={cn("flex items-center gap-3 rounded-card border border-accent/30 bg-accent/10 px-4 py-3", className)}>
      <Sparkles aria-hidden="true" className="h-5 w-5 shrink-0 text-accent" />
      <div className="text-sm">
        <p className="font-semibold text-ink">You earned {earned.toLocaleString("en-US")} points</p>
        {balance !== null && (
          <p className="text-muted">Your balance: {Math.max(balance, 0).toLocaleString("en-US")} points</p>
        )}
      </div>
    </div>
  );
}