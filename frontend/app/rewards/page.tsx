'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import ArchitecturalFrame from '@/components/layout/ArchitecturalFrame';
import RequireAuth from '@/components/auth/RequireAuth';
import { authFetch } from '@/lib/auth';
import {
  Award,
  ArrowUpRight,
  ArrowDownLeft,
  RotateCcw,
  Sparkles,
  CheckCircle2,
  Clock,
} from 'lucide-react';

type PointsLedgerEntry = {
  id: string;
  reservation_id: string | null;
  delta: number;
  reason: string;
  note: string | null;
  created_at: string;
};

const POINTS_PER_DOLLAR = 100;
const MIN_REDEMPTION_POINTS = 500;

function formatReason(reason: string): string {
  switch (reason) {
    case 'stay_earned':
      return 'Stay Completed · Points Earned';
    case 'points_redeemed':
      return 'Checkout Redemption';
    case 'stay_reversed':
      return 'Booking Cancelled · Points Reversed';
    case 'points_refunded':
      return 'Booking Cancelled · Points Refunded';
    default:
      return reason
        .split('_')
        .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
        .join(' ');
  }
}

function formatDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

function RewardsContent() {
  const [balance, setBalance] = useState<number | null>(null);
  const [history, setHistory] = useState<PointsLedgerEntry[]>([]);
  const [historyAvailable, setHistoryAvailable] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;

    async function loadRewards() {
      try {
        const [pointsRes, historyRes] = await Promise.all([
          authFetch('/users/me/points'),
          authFetch('/users/me/points/history'),
        ]);

        if (!pointsRes.ok) {
          throw new Error(`Could not load points balance (HTTP ${pointsRes.status}).`);
        }

        const pointsBody = await pointsRes.json();
        if (!active) return;

        setBalance(typeof pointsBody?.points === 'number' ? pointsBody.points : 0);

        if (historyRes.ok) {
          const historyBody = await historyRes.json().catch(() => null);
          const rows = Array.isArray(historyBody)
            ? historyBody
            : Array.isArray(historyBody?.items)
            ? historyBody.items
            : Array.isArray(historyBody?.history)
            ? historyBody.history
            : [];
          setHistory(rows);
          setHistoryAvailable(true);
        } else if (historyRes.status === 404) {
          // Backend ledger history endpoint (7.2.1) not mounted yet
          setHistoryAvailable(false);
        }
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
        <p role="alert" className="rounded-control bg-danger-soft border border-danger/20 p-4 text-sm text-danger">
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
    <main className="mx-auto max-w-4xl space-y-8 px-4 py-10 sm:px-8 lg:px-12 text-ink">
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
        <div className="md:col-span-7 rounded-card border border-line bg-surface p-6 shadow-sm flex flex-col justify-between space-y-6">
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
                Worth <strong className="text-ink">${dollarValue.toFixed(2)}</strong> in checkout discounts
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
        <div className="md:col-span-5 rounded-card border border-line bg-surface p-6 shadow-sm space-y-4">
          <h2 className="text-xs font-black uppercase tracking-wider text-muted">
            How Points Work
          </h2>
          <ul className="space-y-3 text-xs text-ink">
            <li className="flex items-start gap-2.5">
              <Sparkles className="h-4 w-4 text-accent shrink-0 mt-0.5" />
              <span>
                <strong>Earn automatically:</strong> Collect 1 point for every $1.00 paid on confirmed stays.
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <CheckCircle2 className="h-4 w-4 text-success shrink-0 mt-0.5" />
              <span>
                <strong>Redeem at checkout:</strong> 100 points = $1.00 off (500 points minimum per stay).
              </span>
            </li>
            <li className="flex items-start gap-2.5">
              <RotateCcw className="h-4 w-4 text-muted shrink-0 mt-0.5" />
              <span>
                <strong>Protected on cancellation:</strong> Redeemed points are returned if an eligible booking is cancelled.
              </span>
            </li>
          </ul>
        </div>
      </section>

      {/* Points Activity / Ledger History */}
      <section aria-labelledby="history-heading" className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 id="history-heading" className="text-lg font-bold text-ink">
            Points Activity
          </h2>
          {historyAvailable && history.length > 0 && (
            <span className="text-xs text-muted">{history.length} transaction(s)</span>
          )}
        </div>

        {!historyAvailable ? (
          <div className="rounded-card border border-dashed border-line-strong bg-surface p-8 text-center space-y-2">
            <Clock className="mx-auto h-6 w-6 text-muted" />
            <p className="text-sm font-semibold text-ink">Detailed activity log syncing soon</p>
            <p className="text-xs text-muted max-w-md mx-auto">
              Your live balance above reflects all earned and redeemed points. Itemized ledger entries will appear here once the activity feed endpoint is enabled.
            </p>
          </div>
        ) : history.length === 0 ? (
          <div className="rounded-card border border-dashed border-line-strong bg-surface p-8 text-center space-y-3">
            <p className="text-sm text-muted">
              No points activity yet. Complete your first stay to start earning!
            </p>
            <Link
              href="/hotels"
              className="inline-flex h-9 items-center rounded-control bg-accent px-4 text-xs font-bold text-white hover:bg-accent-hover"
            >
              Explore stays
            </Link>
          </div>
        ) : (
          <ul className="divide-y divide-line rounded-card border border-line bg-surface shadow-sm">
            {history.map((entry) => {
              const isPositive = entry.delta >= 0;
              return (
                <li
                  key={entry.id}
                  className="flex items-center justify-between gap-4 px-5 py-4"
                >
                  <div className="flex items-start gap-3 min-w-0">
                    <div
                      className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${
                        isPositive
                          ? 'bg-success-soft text-success'
                          : 'bg-accent/10 text-accent'
                      }`}
                    >
                      {isPositive ? (
                        <ArrowDownLeft className="h-4 w-4" />
                      ) : (
                        <ArrowUpRight className="h-4 w-4" />
                      )}
                    </div>
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-ink truncate">
                        {formatReason(entry.reason)}
                      </p>
                      <p className="text-xs text-muted truncate">
                        {entry.note || (entry.reservation_id ? `Reservation ${entry.reservation_id}` : 'Account adjustment')}
                      </p>
                      <p className="text-[11px] text-subtle mt-0.5">
                        {formatDate(entry.created_at)}
                      </p>
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <span
                      className={`text-sm font-bold font-mono ${
                        isPositive ? 'text-success' : 'text-ink'
                      }`}
                    >
                      {isPositive ? `+${entry.delta.toLocaleString('en-US')}` : entry.delta.toLocaleString('en-US')} pts
                    </span>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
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