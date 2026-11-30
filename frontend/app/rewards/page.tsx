'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import ArchitecturalFrame from '@/components/layout/ArchitecturalFrame';
import RequireAuth from '@/components/auth/RequireAuth';
import { authFetch } from '@/lib/auth';
import {
  Award,
  ArrowUpRight,
  RotateCcw,
  Sparkles,
  CheckCircle2,
} from 'lucide-react';

const POINTS_PER_DOLLAR = 100;
const MIN_REDEMPTION_POINTS = 500;
const TREASURE_IMAGE_SRC = '/treasure.jpg';

function RewardsContent() {
  const [balance, setBalance] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;

    async function loadRewards() {
      try {
        const pointsRes = await authFetch('/users/me/points');

        if (!pointsRes.ok) {
          throw new Error(`Could not load points balance (HTTP ${pointsRes.status}).`);
        }

        const pointsBody = await pointsRes.json();
        if (!active) return;

        setBalance(typeof pointsBody?.points === 'number' ? pointsBody.points : 0);
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : 'Unable to load rewards right now.');
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    loadRewards();
    return () => {
      active = false;
    };
  }, []);

  if (loading) {
    return <div className="p-12 text-center text-muted font-medium">Loading rewards…</div>;
  }

  if (error) {
    return (
      <main className="max-w-xl mx-auto px-4 py-16 text-center space-y-4">
        <p
          role="alert"
          className="rounded-control bg-danger-soft border border-danger/20 p-4 text-sm text-danger"
        >
          {error}
        </p>
      </main>
    );
  }

  const currentPoints = balance ?? 0;
  const usablePoints = Math.max(0, currentPoints);
  const dollarValue = usablePoints / POINTS_PER_DOLLAR;
  const progressPct = Math.min(100, Math.round((usablePoints / MIN_REDEMPTION_POINTS) * 100));
  const pointsNeeded = Math.max(0, MIN_REDEMPTION_POINTS - usablePoints);

  return (
    <main className="mx-auto w-full max-w-6xl space-y-8 px-4 py-10 sm:px-8 lg:px-10 text-ink">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4 border-b border-line pb-6">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 bg-accent" />
            <span className="text-[11px] font-black uppercase tracking-[0.2em] text-muted">
              LOYALTY PROGRAM · LIKEHOME REWARDS
            </span>
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-ink">Rewards &amp; Points</h1>
          <p className="text-sm text-muted">
            Earn 1 point per $1 spent on every stay and redeem toward future bookings.
          </p>
        </div>
        <Link
          href="/hotels"
          className="inline-flex items-center gap-2 rounded-control bg-ink px-4 py-2.5 text-xs font-bold uppercase tracking-wider text-white hover:opacity-90 transition-opacity self-start sm:self-auto"
        >
          Book a stay <ArrowUpRight className="w-4 h-4" />
        </Link>
      </div>

      {/* Balance & Redemption Progress Card */}
      <section className="grid grid-cols-1 md:grid-cols-12 gap-6">
        <div className="md:col-span-7 rounded-card border border-line bg-surface p-6 sm:p-8 shadow-sm flex flex-col justify-between space-y-6">
          <div className="flex items-start justify-between gap-4">
            <div className="space-y-1">
              <span className="text-xs font-bold uppercase tracking-wider text-muted">
                Available Balance
              </span>
              <div className="flex items-baseline gap-2.5">
                <span className="text-4xl sm:text-5xl font-black tracking-tight text-ink">
                  {currentPoints.toLocaleString('en-US')}
                </span>
                <span className="text-sm font-bold text-muted">pts</span>
              </div>
              <p className="text-xs text-muted">
                Worth <strong className="text-ink">${dollarValue.toFixed(2)}</strong> in checkout
                discounts
              </p>
            </div>
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-accent/10 text-accent shrink-0">
              <Award className="h-6 w-6" />
            </div>
          </div>

          <div className="space-y-2 pt-2 border-t border-line">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-ink">
                {usablePoints >= MIN_REDEMPTION_POINTS
                  ? 'Ready to redeem at checkout'
                  : `${pointsNeeded.toLocaleString('en-US')} pts until first $5.00 reward`}
              </span>
              <span className="font-mono text-muted">
                {Math.min(usablePoints, MIN_REDEMPTION_POINTS).toLocaleString('en-US')} /{' '}
                {MIN_REDEMPTION_POINTS.toLocaleString('en-US')} pts
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-surface-muted">
              <div
                className="h-full bg-accent transition-all duration-500"
                style={{ width: `${progressPct}%` }}
              />
            </div>
          </div>
        </div>

        {/* Program Rules Card */}
        <div className="md:col-span-5 rounded-card border border-line bg-surface p-6 sm:p-8 shadow-sm space-y-4">
          <h2 className="text-xs font-black uppercase tracking-wider text-muted">
            How Points Work
          </h2>
          <ul className="space-y-3 text-xs text-ink">
            <li className="flex items-start gap-2.5">
              <Sparkles className="h-4 w-4 text-accent shrink-0 mt-0.5" />
              <span>
                <strong>Earn automatically:</strong> Collect 1 point for every $1.00 paid on
                confirmed stays.
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <CheckCircle2 className="h-4 w-4 text-success shrink-0 mt-0.5" />
              <span>
                <strong>Redeem at checkout:</strong> 100 points = $1.00 off (500 points minimum
                per stay).
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <RotateCcw className="h-4 w-4 text-muted shrink-0 mt-0.5" />
              <span>
                <strong>Protected on cancellation:</strong> Redeemed points are returned if an
                eligible booking is cancelled.
              </span>
            </li>
          </ul>
        </div>
      </section>

      {/* Bottom Rewards Artwork */}
      <section aria-label="Rewards illustration" className="pt-2">
        <img
          src={TREASURE_IMAGE_SRC}
          alt="Start Experiencing Rewarding Travel Today"
          className="w-full h-auto max-h-[46vh] object-contain mx-auto"
          style={{
            clipPath: 'ellipse(75% 100% at 50% 100%)',
          }}
        />
      </section>
    </main>
  );
}

export default function RewardsPage() {
  return (
    <RequireAuth>
      <ArchitecturalFrame step="04" railLabel="REWARDS">
        <RewardsContent />
      </ArchitecturalFrame>
    </RequireAuth>
  );
}