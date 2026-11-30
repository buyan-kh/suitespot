'use client';
import { Suspense, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import Link from 'next/link';
import ArchitecturalFrame from '@/components/layout/ArchitecturalFrame';
import RequireAuth from '@/components/auth/RequireAuth';
import PriceBreakdown, { type PriceLine } from '@/components/checkout/PriceBreakdown';
import CancellationPolicy from '@/components/policy/CancellationPolicy';
import PointsEarned from '@/components/rewards/PointsEarned';
import { authFetch } from '@/lib/auth';
import {
  ShieldCheck,
  Lock,
  CreditCard,
  CheckCircle2,
  ArrowRight,
  Clock,
  Sparkles,
  Copy,
  Check,
  Mail,
  Phone,
  Award,
} from 'lucide-react';

type ReservationCard = {
  id: string;
  status: string;
  hotel: {
    id: string;
    name: string;
    city: string;
    image?: { url: string; alt: string; sizes?: { medium?: string } } | null;
  };
  room: { id: string; room_type: string; room_number: string };
  check_in: string;
  check_out: string;
  nights: number;
  num_guests: number;
  total_price: number;
  amount_paid: number;
  hold_expires_at: string | null;
};

type BreakdownResponse = {
  rate_per_night: number;
  nights: number;
  subtotal: number;
  fees: PriceLine[];
  tax: number;
  total: number;
  fees_itemized: boolean;
};

type RedemptionQuote = {
  points_requested: number;
  points_applied: number;
  dollar_discount: number;
  new_total: number;
  balance_before: number;
  balance_after: number;
  points_per_dollar: number;
  min_redemption_points: number;
};

type ReservationDetail = {
  id: string;
  hotelName: string;
  roomTitle: string;
  imageUrl?: string;
  checkIn: string;
  checkOut: string;
  nights: number;
  nightlyRate: number;
  totalPrice: number;
  holdExpiresAt: string | null;
};

const POINTS_PER_DOLLAR = 100;
const MIN_REDEMPTION_POINTS = 500;

function computeSecondsLeft(expiresAt: string | null): number {
  if (!expiresAt) return 15 * 60;
  const diff = Math.floor((Date.parse(expiresAt) - Date.now()) / 1000);
  return Math.max(0, diff);
}

function extractApiError(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') return detail[0].msg;
  if (typeof detail === 'string') return detail;
  if (detail && typeof (detail as { message?: unknown }).message === 'string') {
    return String((detail as { message: string }).message);
  }
  return fallback;
}

function CheckoutContent({ reservationId }: { reservationId: string }) {
  const [reservation, setReservation] = useState<ReservationDetail | null>(null);
  const [breakdown, setBreakdown] = useState<BreakdownResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [paymentError, setPaymentError] = useState('');
  const [isProcessing, setIsProcessing] = useState(false);
  const [isPaid, setIsPaid] = useState(false);
  const [copied, setCopied] = useState(false);
  const [timeLeft, setTimeLeft] = useState(15 * 60);

  // Loyalty Points & Redemption State (Task 7.3.3)
  const [pointsBalance, setPointsBalance] = useState<number | null>(null);
  const [pointsInput, setPointsInput] = useState('');
  const [quoteEntry, setQuoteEntry] = useState<{ key: string; data: RedemptionQuote } | null>(null);
  const [quoteErrorEntry, setQuoteErrorEntry] = useState<{ key: string; message: string } | null>(null);
  const [quotingKey, setQuotingKey] = useState<string | null>(null);
  const [applyingPoints, setApplyingPoints] = useState(false);
  const [appliedRedemption, setAppliedRedemption] = useState<RedemptionQuote | null>(null);
  const [applyError, setApplyError] = useState('');

  // Guest Details State
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [specialRequests, setSpecialRequests] = useState('');

  // Payment Form State
  const [cardholderName, setCardholderName] = useState('');
  const [cardNumber, setCardNumber] = useState('');
  const [expiry, setExpiry] = useState('');
  const [cvc, setCvc] = useState('');
  const [postalCode, setPostalCode] = useState('');
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const interval = setInterval(() => {
      setTimeLeft((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function loadReservation() {
      try {
        const [res, breakdownRes, pointsRes] = await Promise.all([
          authFetch('/me/reservations'),
          authFetch(`/reservations/${encodeURIComponent(reservationId)}/breakdown`),
          authFetch('/users/me/points'),
        ]);
        if (!res.ok) throw new Error(`Could not load reservation (HTTP ${res.status}).`);
        const data = await res.json();
        const breakdownData: BreakdownResponse | null = breakdownRes.ok
          ? await breakdownRes.json().catch(() => null)
          : null;
        const pointsData: { points?: number } | null = pointsRes.ok
          ? await pointsRes.json().catch(() => null)
          : null;
        if (cancelled) return;

        if (typeof pointsData?.points === 'number') {
          setPointsBalance(pointsData.points);
        }

        const all: ReservationCard[] = [
          ...(data.upcoming || []),
          ...(data.past || []),
          ...(data.cancelled || []),
        ];
        const match = all.find((r) => r.id === reservationId);
        if (!match) {
          setLoadError('This reservation hold could not be found or has already expired.');
          return;
        }
        if (match.status === 'confirmed') {
          setIsPaid(true);
        } else if (match.status === 'cancelled' || match.status === 'completed') {
          setLoadError(`This reservation is ${match.status} and cannot be paid.`);
          return;
        }

        const nights = Math.max(1, breakdownData?.nights ?? match.nights);
        const totalPrice = breakdownData?.total ?? match.total_price;
        const nightlyRate =
          breakdownData?.rate_per_night ?? Math.round((totalPrice / nights) * 100) / 100;

        setBreakdown(breakdownData);
        setReservation({
          id: match.id,
          hotelName: match.hotel.name,
          roomTitle: `${match.room.room_type} · Room ${match.room.room_number}`,
          imageUrl: match.hotel.image?.sizes?.medium || match.hotel.image?.url,
          checkIn: match.check_in,
          checkOut: match.check_out,
          nights,
          nightlyRate,
          totalPrice,
          holdExpiresAt: match.hold_expires_at,
        });
        setTimeLeft(computeSecondsLeft(match.hold_expires_at));
      } catch (err) {
        if (!cancelled) {
          setLoadError(err instanceof Error ? err.message : 'Failed to load reservation.');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    loadReservation();
    return () => {
      cancelled = true;
    };
  }, [reservationId]);

  const existingDiscountLine = breakdown?.fees.find((f) => f.label === 'Points discount');
  const alreadyRedeemed = Boolean(appliedRedemption || existingDiscountLine);
  const currentTotal = breakdown?.total ?? reservation?.totalPrice ?? 0;

  const maxRedeemablePoints =
    pointsBalance !== null && pointsBalance >= MIN_REDEMPTION_POINTS
      ? Math.min(pointsBalance, Math.round(currentTotal * POINTS_PER_DOLLAR))
      : 0;
  const canRedeem = !alreadyRedeemed && maxRedeemablePoints >= MIN_REDEMPTION_POINTS;

  const parsedPoints = Number.parseInt(pointsInput, 10);
  const hasPointsInput = Boolean(pointsInput.trim());
  const pointsFormatError =
    hasPointsInput && (Number.isNaN(parsedPoints) || parsedPoints <= 0)
      ? 'Enter a positive number of points.'
      : hasPointsInput && parsedPoints < MIN_REDEMPTION_POINTS
      ? `Minimum redemption is ${MIN_REDEMPTION_POINTS.toLocaleString('en-US')} points ($5.00).`
      : '';

  const quoteKey = `${reservation?.id ?? ''}|${pointsInput}`;
  const shouldQuotePoints =
    Boolean(reservation) && !alreadyRedeemed && hasPointsInput && !pointsFormatError;

  const redemptionQuote =
    shouldQuotePoints && quoteEntry?.key === quoteKey ? quoteEntry.data : null;
  const quotingPoints = shouldQuotePoints && quotingKey === quoteKey;
  const redemptionError =
    applyError ||
    pointsFormatError ||
    (shouldQuotePoints && quoteErrorEntry?.key === quoteKey ? quoteErrorEntry.message : '');

  // Live quote preview when user types a valid point amount (Task 7.3.3)
  useEffect(() => {
    if (!shouldQuotePoints || !reservation) return;

    const abort = new AbortController();
    const timer = setTimeout(async () => {
      setQuotingKey(quoteKey);
      setQuoteErrorEntry(null);
      try {
        const res = await authFetch(
          `/reservations/${encodeURIComponent(reservation.id)}/redemption/quote?points=${parsedPoints}`,
          { signal: abort.signal }
        );
        const body = await res.json().catch(() => null);
        if (abort.signal.aborted) return;
        if (!res.ok) {
          setQuoteEntry(null);
          setQuoteErrorEntry({
            key: quoteKey,
            message: extractApiError(body, 'Unable to preview points discount.'),
          });
        } else {
          setQuoteEntry({ key: quoteKey, data: body as RedemptionQuote });
        }
      } catch (err) {
        if (!abort.signal.aborted && (err as Error)?.name !== 'AbortError') {
          setQuoteEntry(null);
          setQuoteErrorEntry({
            key: quoteKey,
            message: 'Could not preview points right now.',
          });
        }
      } finally {
        if (!abort.signal.aborted) setQuotingKey(null);
      }
    }, 250);

    return () => {
      clearTimeout(timer);
      abort.abort();
    };
  }, [shouldQuotePoints, reservation, quoteKey, parsedPoints]);

  const handleApplyPoints = async () => {
    if (!reservation || alreadyRedeemed || applyingPoints) return;
    const parsed = Number.parseInt(pointsInput, 10);
    if (Number.isNaN(parsed) || parsed < MIN_REDEMPTION_POINTS) {
      setApplyError(`Enter at least ${MIN_REDEMPTION_POINTS.toLocaleString('en-US')} points.`);
      return;
    }

    setApplyingPoints(true);
    setApplyError('');
    try {
      const res = await authFetch(
        `/reservations/${encodeURIComponent(reservation.id)}/redemption/apply`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ points: parsed }),
        }
      );
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        setApplyError(extractApiError(body, 'Could not apply points to this reservation.'));
        return;
      }

      const applied = body as RedemptionQuote;
      setAppliedRedemption(applied);
      setQuoteEntry(null);
      setPointsBalance(applied.balance_after);

      // Refresh breakdown so "Points discount" and updated total render in PriceBreakdown
      const breakdownRes = await authFetch(
        `/reservations/${encodeURIComponent(reservation.id)}/breakdown`
      );
      const refreshedBreakdown: BreakdownResponse | null = breakdownRes.ok
        ? await breakdownRes.json().catch(() => null)
        : null;
      if (refreshedBreakdown) {
        setBreakdown(refreshedBreakdown);
      }
      setReservation((prev) =>
        prev
          ? {
              ...prev,
              totalPrice: refreshedBreakdown?.total ?? applied.new_total,
              nightlyRate: refreshedBreakdown?.rate_per_night ?? prev.nightlyRate,
            }
          : prev
      );
    } catch {
      setApplyError("Can't reach the server right now. Please try again.");
    } finally {
      setApplyingPoints(false);
    }
  };

  const formatTime = (secs: number) => {
    const mins = Math.floor(secs / 60);
    const s = secs % 60;
    return `${mins}:${s < 10 ? '0' : ''}${s}`;
  };

  const handleCardNumberChange = (value: string) => {
    const raw = value.replace(/\D/g, '').slice(0, 16);
    const formatted = raw.match(/.{1,4}/g)?.join(' ') || raw;
    setCardNumber(formatted);
    if (errors.cardNumber) setErrors((prev) => ({ ...prev, cardNumber: '' }));
  };

  const handleExpiryChange = (value: string) => {
    const raw = value.replace(/\D/g, '').slice(0, 4);
    let formatted = raw;
    if (raw.length >= 3) {
      formatted = `${raw.slice(0, 2)}/${raw.slice(2, 4)}`;
    }
    setExpiry(formatted);
    if (errors.expiry) setErrors((prev) => ({ ...prev, expiry: '' }));
  };

  const handleCvcChange = (value: string) => {
    const raw = value.replace(/\D/g, '').slice(0, 4);
    setCvc(raw);
    if (errors.cvc) setErrors((prev) => ({ ...prev, cvc: '' }));
  };

  const validate = (): boolean => {
    const next: Record<string, string> = {};
    const digitsOnly = cardNumber.replace(/\s/g, '');
    if (!fullName.trim()) next.fullName = 'Full name is required.';
    if (!email.trim() || !email.includes('@')) next.email = 'Valid email required for confirmation.';
    if (!cardholderName.trim()) next.cardholderName = 'Enter name on card.';
    if (digitsOnly.length < 15) next.cardNumber = 'Enter a valid 16-digit card number.';
    if (!/^(0[1-9]|1[0-2])\/\d{2}$/.test(expiry)) next.expiry = 'MM/YY required.';
    if (cvc.length < 3) next.cvc = 'Enter CVC.';
    if (!postalCode.trim()) next.postalCode = 'Enter ZIP code.';
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handlePaymentSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reservation || !validate()) return;
    setPaymentError('');
    setIsProcessing(true);
    try {
      const payableTotal = breakdown?.total ?? reservation.totalPrice;

      // Step 1: Verify displayed total matches backend before charging (Task 3.2.2)
      const verifyRes = await authFetch(
        `/reservations/${encodeURIComponent(reservation.id)}/verify-total`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ displayed_total: payableTotal }),
        }
      );
      if (!verifyRes.ok) {
        const vBody = await verifyRes.json().catch(() => null);
        const detail = Array.isArray(vBody?.detail) ? vBody.detail[0] : null;
        if (detail?.type === 'total_mismatch' && detail?.ctx?.expected_total) {
          const updatedTotal = Number(detail.ctx.expected_total);
          const refreshedRes = await authFetch(
            `/reservations/${encodeURIComponent(reservation.id)}/breakdown`
          );
          const refreshedBreakdown: BreakdownResponse | null = refreshedRes.ok
            ? await refreshedRes.json().catch(() => null)
            : null;
          if (refreshedBreakdown) {
            setBreakdown(refreshedBreakdown);
          }
          setReservation((prev) =>
            prev
              ? {
                  ...prev,
                  totalPrice: refreshedBreakdown?.total ?? updatedTotal,
                  nightlyRate:
                    refreshedBreakdown?.rate_per_night ??
                    Math.round((updatedTotal / prev.nights) * 100) / 100,
                }
              : prev
          );
          setPaymentError(
            `The stay total updated to $${updatedTotal.toFixed(2)}. Review the new total and click Pay again.`
          );
          return;
        }
        setPaymentError(detail?.msg || 'This reservation can no longer be paid.');
        return;
      }

      // Step 2: Confirm payment with backend (Task 3.1.2 / 3.1.3)
      const transactionId =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? `sandbox_${crypto.randomUUID()}`
          : `sandbox_${reservation.id}_${Date.now()}`;
      const chargeRes = await authFetch(
        `/reservations/${encodeURIComponent(reservation.id)}/confirm`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            amount: payableTotal,
            payment_method: 'card',
            transaction_id: transactionId,
          }),
        }
      );
      if (!chargeRes.ok) {
        const cBody = await chargeRes.json().catch(() => null);
        setPaymentError(
          extractApiError(
            cBody,
            'Card payment was declined or could not be processed. Please check your card and retry.'
          )
        );
        return;
      }
      setIsPaid(true);
    } catch {
      setPaymentError("Can't reach the payment server right now. Please try again.");
    } finally {
      setIsProcessing(false);
    }
  };

  const handleCopyCode = () => {
    if (!reservation) return;
    navigator.clipboard.writeText(reservation.id);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  if (loading) {
    return <div className="p-12 text-center text-muted font-medium">Loading checkout details…</div>;
  }

  if (loadError || !reservation) {
    return (
      <main className="max-w-xl mx-auto px-4 py-16 text-center space-y-4">
        <p role="alert" className="rounded-control bg-danger-soft border border-danger/20 p-4 text-sm text-danger">
          {loadError || 'Reservation not found.'}
        </p>
        <Link
          href="/hotels"
          className="inline-flex items-center gap-2 bg-ink text-white font-bold text-sm px-5 py-2.5 rounded-control"
        >
          Browse hotels
        </Link>
      </main>
    );
  }

  const displayTotal = breakdown?.total ?? reservation.totalPrice;
  const displayFees: PriceLine[] = breakdown?.fees ?? [];
  const displayTaxes: PriceLine[] =
    breakdown && breakdown.tax > 0 ? [{ label: 'Taxes', amount: breakdown.tax }] : [];

  // Confirmation View (with Task 7.1.3 PointsEarned banner)
  if (isPaid) {
    return (
      <main className="max-w-2xl mx-auto px-4 sm:px-8 py-16 text-center space-y-6">
        <div className="flex justify-center">
          <div className="w-16 h-16 rounded-full bg-emerald-100 flex items-center justify-center">
            <CheckCircle2 className="w-10 h-10 text-emerald-600" />
          </div>
        </div>
        <div className="space-y-1">
          <h1 className="text-3xl font-bold text-ink">Booking Confirmed!</h1>
          <p className="text-sm text-muted">
            {email ? (
              <>
                Confirmation sent to <span className="text-ink font-semibold">{email}</span>.
              </>
            ) : (
              'Your stay has been confirmed.'
            )}
          </p>
        </div>

        <div className="text-left">
          <PointsEarned total={displayTotal} />
        </div>

        <div className="border border-line rounded-card bg-surface p-6 text-left space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-line">
            <div>
              <span className="text-xs uppercase text-muted font-bold tracking-wider">Booking Reference</span>
              <p className="text-lg font-bold text-ink tracking-wide">{reservation.id}</p>
            </div>
            <button
              type="button"
              onClick={handleCopyCode}
              className="flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-control border border-line bg-surface hover:bg-surface-muted transition-colors cursor-pointer"
            >
              {copied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          <div className="space-y-1 text-sm pb-3 border-b border-line">
            <span className="text-xs text-muted block">{reservation.hotelName}</span>
            <span className="font-semibold text-ink capitalize">{reservation.roomTitle}</span>
          </div>
          {fullName && (
            <div className="space-y-1 text-sm pb-3 border-b border-line">
              <span className="text-xs text-muted block">Guest</span>
              <span className="font-semibold text-ink">
                {fullName} {phone ? `(${phone})` : ''}
              </span>
            </div>
          )}
          <div className="grid grid-cols-2 gap-4 text-sm pb-3 border-b border-line">
            <div>
              <span className="text-xs text-muted block">Check-in</span>
              <span className="font-semibold text-ink">{reservation.checkIn}</span>
            </div>
            <div>
              <span className="text-xs text-muted block">Check-out</span>
              <span className="font-semibold text-ink">{reservation.checkOut}</span>
            </div>
          </div>
          <div className="flex justify-between items-center text-sm pt-1">
            <span className="text-muted">Total Paid</span>
            <span className="text-xl font-bold text-ink">${displayTotal.toFixed(2)}</span>
          </div>
        </div>
        <div className="flex flex-wrap justify-center gap-3">
          <Link
            href="/bookings"
            className="inline-flex items-center gap-2 bg-ink hover:opacity-90 text-white font-bold text-sm px-6 py-3 rounded-control transition-all"
          >
            View My Bookings <ArrowRight className="w-4 h-4" />
          </Link>
          <Link
            href="/hotels"
            className="inline-flex items-center gap-2 border border-line bg-surface hover:bg-surface-muted text-ink font-bold text-sm px-6 py-3 rounded-control transition-all"
          >
            Explore More Stays
          </Link>
        </div>
      </main>
    );
  }

  // Checkout View
  return (
    <main className="px-4 sm:px-8 lg:px-12 py-10 space-y-8 text-ink">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4 border-b border-line pb-6">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 bg-accent" />
            <span className="text-[11px] font-black uppercase tracking-[0.2em] text-muted">
              STEP 02 OF 03 · RESERVATION
            </span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight">Confirm &amp; Pay</h1>
          <p className="text-xs text-muted font-medium">
            Provide guest information and complete payment to confirm your booking
          </p>
        </div>
        {/* 15-Minute Hold Indicator */}
        <div
          className={`inline-flex items-center gap-2 border px-3.5 py-1.5 rounded-full text-xs font-semibold self-start sm:self-auto ${
            timeLeft > 0
              ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
              : 'bg-danger-soft border-danger/20 text-danger'
          }`}
        >
          <Clock className="w-3.5 h-3.5 animate-pulse" />
          <span>{timeLeft > 0 ? `Hold reserved for ${formatTime(timeLeft)}` : 'Hold expired'}</span>
        </div>
      </div>

      {paymentError && (
        <div
          role="alert"
          className="p-4 text-sm text-danger bg-danger-soft border border-danger/20 rounded-control font-medium"
        >
          {paymentError}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
        {/* Left Column: Guest, Rewards & Payment Info (7 Cols) */}
        <div className="lg:col-span-7 space-y-6">
          <form onSubmit={handlePaymentSubmit} autoComplete="off" className="space-y-6">
            {/* 1. Guest Information Card */}
            <div className="bg-surface border border-line rounded-card p-6 space-y-5">
              <div className="flex items-center justify-between border-b border-line pb-4">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-black tracking-wider text-muted">01 /</span>
                  <h2 className="text-sm font-bold uppercase tracking-wider text-ink">Guest Information</h2>
                </div>
                <span className="text-xs text-muted">Primary Guest</span>
              </div>
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <label htmlFor="fullName" className="text-xs font-bold text-muted uppercase tracking-wider">
                    Full Name
                  </label>
                  <input
                    id="fullName"
                    type="text"
                    value={fullName}
                    onChange={(e) => {
                      setFullName(e.target.value);
                      if (errors.fullName) setErrors((prev) => ({ ...prev, fullName: '' }));
                    }}
                    placeholder="First Last"
                    className="w-full px-3.5 py-2.5 rounded-control border border-line bg-canvas text-sm text-ink focus:outline-none focus:border-ink transition-colors"
                  />
                  {errors.fullName && <p className="text-xs text-danger font-medium">{errors.fullName}</p>}
                </div>
                <div className="grid sm:grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <label htmlFor="email" className="text-xs font-bold text-muted uppercase tracking-wider">
                      Email Address
                    </label>
                    <div className="relative">
                      <input
                        id="email"
                        type="email"
                        value={email}
                        onChange={(e) => {
                          setEmail(e.target.value);
                          if (errors.email) setErrors((prev) => ({ ...prev, email: '' }));
                        }}
                        placeholder="email@example.com"
                        className="w-full pl-3.5 pr-9 py-2.5 rounded-control border border-line bg-canvas text-sm text-ink focus:outline-none focus:border-ink transition-colors"
                      />
                      <Mail className="w-4 h-4 text-muted absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    </div>
                    {errors.email && <p className="text-xs text-danger font-medium">{errors.email}</p>}
                  </div>
                  <div className="space-y-1.5">
                    <label htmlFor="phone" className="text-xs font-bold text-muted uppercase tracking-wider">
                      Phone Number
                    </label>
                    <div className="relative">
                      <input
                        id="phone"
                        type="tel"
                        value={phone}
                        onChange={(e) => setPhone(e.target.value)}
                        placeholder="(123) 456-7890"
                        className="w-full pl-3.5 pr-9 py-2.5 rounded-control border border-line bg-canvas text-sm text-ink focus:outline-none focus:border-ink transition-colors"
                      />
                      <Phone className="w-4 h-4 text-muted absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    </div>
                  </div>
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="specialRequests" className="text-xs font-bold text-muted uppercase tracking-wider">
                    Special Requests <span className="text-[10px] lowercase text-muted font-normal">(optional)</span>
                  </label>
                  <input
                    id="specialRequests"
                    type="text"
                    value={specialRequests}
                    onChange={(e) => setSpecialRequests(e.target.value)}
                    placeholder="e.g. High floor, quiet room, late check-in"
                    className="w-full px-3.5 py-2.5 rounded-control border border-line bg-canvas text-sm text-ink focus:outline-none focus:border-ink transition-colors"
                  />
                </div>
              </div>
            </div>

            {/* 2. Loyalty Points Redemption Card (Task 7.3.3) */}
            {(pointsBalance !== null || alreadyRedeemed) && (
              <div className="bg-surface border border-line rounded-card p-6 space-y-4">
                <div className="flex items-center justify-between border-b border-line pb-4">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-black tracking-wider text-muted">02 /</span>
                    <h2 className="text-sm font-bold uppercase tracking-wider text-ink">
                      Redeem Reward Points
                    </h2>
                  </div>
                  {pointsBalance !== null && (
                    <span className="inline-flex items-center gap-1.5 text-xs font-bold text-ink">
                      <Award className="w-3.5 h-3.5 text-accent" />
                      {Math.max(0, pointsBalance).toLocaleString('en-US')} pts available
                    </span>
                  )}
                </div>

                {alreadyRedeemed ? (
                  <div className="flex items-center justify-between rounded-control border border-success/30 bg-success-soft px-4 py-3 text-sm">
                    <div className="flex items-center gap-2.5">
                      <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
                      <span className="font-semibold text-ink">
                        {appliedRedemption
                          ? `Applied ${appliedRedemption.points_applied.toLocaleString('en-US')} pts (-$${appliedRedemption.dollar_discount.toFixed(2)})`
                          : `Points discount applied (-$${Math.abs(existingDiscountLine?.amount ?? 0).toFixed(2)})`}
                      </span>
                    </div>
                    <span className="text-xs font-medium text-muted">Locked in</span>
                  </div>
                ) : !canRedeem ? (
                  <p className="text-xs text-muted">
                    You need at least {MIN_REDEMPTION_POINTS.toLocaleString('en-US')} points ($5.00) to redeem on a stay.
                    You&apos;ll earn {Math.floor(displayTotal).toLocaleString('en-US')} points when you complete this booking.
                  </p>
                ) : (
                  <div className="space-y-3">
                    <div className="flex flex-col sm:flex-row gap-2.5">
                      <div className="relative flex-1">
                        <input
                          id="redeemPoints"
                          type="number"
                          inputMode="numeric"
                          min={MIN_REDEMPTION_POINTS}
                          max={maxRedeemablePoints}
                          step={100}
                          value={pointsInput}
                          onChange={(e) => {
                            setPointsInput(e.target.value);
                            if (applyError) setApplyError('');
                          }}
                          placeholder={`Min ${MIN_REDEMPTION_POINTS} – Max ${maxRedeemablePoints}`}
                          aria-label="Points to redeem"
                          className="w-full px-3.5 py-2.5 rounded-control border border-line bg-canvas text-sm font-mono text-ink focus:outline-none focus:border-ink transition-colors"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            setPointsInput(String(maxRedeemablePoints));
                            if (applyError) setApplyError('');
                          }}
                        >
                          Use max ({maxRedeemablePoints.toLocaleString('en-US')})
                        </button>
                      </div>
                      <button
                        type="button"
                        onClick={handleApplyPoints}
                        disabled={!redemptionQuote || quotingPoints || applyingPoints}
                        className="px-5 py-2.5 rounded-control bg-accent hover:bg-accent-hover text-white font-bold text-xs uppercase tracking-wider transition-colors cursor-pointer disabled:opacity-50"
                      >
                        {applyingPoints ? 'Applying…' : 'Apply points'}
                      </button>
                    </div>

                    <p className="text-[11px] text-muted">
                      100 points = $1.00 · Minimum {MIN_REDEMPTION_POINTS.toLocaleString('en-US')} points ($5.00) · Can be applied once per booking.
                    </p>

                    {quotingPoints && (
                      <p className="text-xs text-muted">Calculating discount…</p>
                    )}

                    {redemptionError && (
                      <p role="alert" className="text-xs text-danger font-medium">
                        {redemptionError}
                      </p>
                    )}

                    {redemptionQuote && !redemptionError && (
                      <div className="rounded-control border border-accent/30 bg-accent/5 px-3.5 py-2.5 text-xs flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-ink">
                          Redeem {redemptionQuote.points_applied.toLocaleString('en-US')} pts for{' '}
                          <span className="text-accent">-${redemptionQuote.dollar_discount.toFixed(2)}</span> off
                        </span>
                        <span className="text-muted">
                          New total: <strong className="text-ink">${redemptionQuote.new_total.toFixed(2)}</strong>
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* 3. Payment Card Box */}
            <div className="bg-surface border border-line rounded-card p-6 space-y-5">
              <div className="flex items-center justify-between border-b border-line pb-4">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-black tracking-wider text-muted">
                    {pointsBalance !== null || alreadyRedeemed ? '03 /' : '02 /'}
                  </span>
                  <h2 className="text-sm font-bold uppercase tracking-wider text-ink">Payment Method</h2>
                </div>
                <div className="flex items-center gap-1.5 text-xs text-muted">
                  <Lock className="w-3 h-3" />
                  <span>256-bit SSL encrypted</span>
                </div>
              </div>
              <div className="space-y-1.5">
                <label htmlFor="billingName" className="text-xs font-bold text-muted uppercase tracking-wider">
                  Cardholder Name
                </label>
                <input
                  id="billingName"
                  name="billingName"
                  autoComplete="off"
                  type="text"
                  value={cardholderName}
                  onChange={(e) => {
                    setCardholderName(e.target.value);
                    if (errors.cardholderName) setErrors((prev) => ({ ...prev, cardholderName: '' }));
                  }}
                  placeholder="First Last"
                  className="w-full px-3.5 py-2.5 rounded-control border border-line bg-canvas text-sm text-ink focus:outline-none focus:border-ink transition-colors"
                />
                {errors.cardholderName && (
                  <p className="text-xs text-danger font-medium">{errors.cardholderName}</p>
                )}
              </div>
              <div className="space-y-1.5">
                <label htmlFor="accNum" className="text-xs font-bold text-muted uppercase tracking-wider">
                  Card Number
                </label>
                <div className="relative">
                  <input
                    id="accNum"
                    name="accNum"
                    autoComplete="off"
                    type="text"
                    inputMode="numeric"
                    maxLength={19}
                    value={cardNumber}
                    onChange={(e) => handleCardNumberChange(e.target.value)}
                    placeholder="1234 1234 1234 1234"
                    className="w-full pl-3.5 pr-10 py-2.5 rounded-control border border-line bg-canvas text-sm font-mono text-ink focus:outline-none focus:border-ink transition-colors"
                  />
                  <CreditCard className="w-4 h-4 text-muted absolute right-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                </div>
                {errors.cardNumber && (
                  <p className="text-xs text-danger font-medium">{errors.cardNumber}</p>
                )}
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div className="space-y-1.5">
                  <label htmlFor="expiry" className="text-xs font-bold text-muted uppercase tracking-wider">
                    Expiration
                  </label>
                  <input
                    id="expiry"
                    type="text"
                    inputMode="numeric"
                    maxLength={5}
                    value={expiry}
                    onChange={(e) => handleExpiryChange(e.target.value)}
                    placeholder="MM/YY"
                    className="w-full px-3 py-2.5 text-center rounded-control border border-line bg-canvas text-sm font-mono text-ink focus:outline-none focus:border-ink transition-colors"
                  />
                  {errors.expiry && <p className="text-xs text-danger font-medium">{errors.expiry}</p>}
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="cvc" className="text-xs font-bold text-muted uppercase tracking-wider">
                    CVC
                  </label>
                  <input
                    id="cvc"
                    type="text"
                    inputMode="numeric"
                    maxLength={4}
                    value={cvc}
                    onChange={(e) => handleCvcChange(e.target.value)}
                    placeholder="123"
                    className="w-full px-3 py-2.5 text-center rounded-control border border-line bg-canvas text-sm font-mono text-ink focus:outline-none focus:border-ink transition-colors"
                  />
                  {errors.cvc && <p className="text-xs text-danger font-medium">{errors.cvc}</p>}
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="postalCode" className="text-xs font-bold text-muted uppercase tracking-wider">
                    ZIP Code
                  </label>
                  <input
                    id="postalCode"
                    type="text"
                    inputMode="numeric"
                    maxLength={10}
                    value={postalCode}
                    onChange={(e) => {
                      setPostalCode(e.target.value);
                      if (errors.postalCode) setErrors((prev) => ({ ...prev, postalCode: '' }));
                    }}
                    placeholder="12345"
                    className="w-full px-3 py-2.5 text-center rounded-control border border-line bg-canvas text-sm text-ink focus:outline-none focus:border-ink transition-colors"
                  />
                  {errors.postalCode && <p className="text-xs text-danger font-medium">{errors.postalCode}</p>}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2.5 p-3.5 rounded-card bg-surface-muted border border-line text-xs text-muted font-medium">
              <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0" />
              <span>Sandbox payment mode active · Safe test transaction with zero charge.</span>
            </div>

            <button
              type="submit"
              disabled={isProcessing}
              className="w-full py-3.5 rounded-control bg-ink hover:opacity-90 text-white font-bold text-sm tracking-wide transition-all shadow-sm flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50"
            >
              {isProcessing ? (
                <span>Verifying &amp; charging…</span>
              ) : (
                <>
                  <span>Pay ${displayTotal.toFixed(2)} &amp; Confirm Booking</span>
                  <ArrowRight className="w-4 h-4" />
                </>
              )}
            </button>
          </form>
        </div>

        {/* Right Column: Sticky Summary & Price Breakdown (5 Cols) */}
        <aside className="lg:col-span-5 bg-surface border border-line rounded-card p-6 space-y-6 sticky top-6 shadow-sm">
          {reservation.imageUrl && (
            /* eslint-disable-next-line @next/next/no-img-element */
            <img
              src={reservation.imageUrl}
              alt={reservation.hotelName}
              className="h-44 w-full rounded-card border border-line object-cover"
            />
          )}

          <div className="space-y-1">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-muted">
              <Sparkles className="w-3.5 h-3.5 text-amber-500" />
              <span>Boutique Stay</span>
            </div>
            <h2 className="text-lg font-bold text-ink">{reservation.hotelName}</h2>
            <p className="text-xs text-muted capitalize">{reservation.roomTitle}</p>
          </div>

          <div className="grid grid-cols-2 gap-3 p-3 rounded-control bg-canvas border border-line text-xs">
            <div>
              <span className="text-muted block text-[10px] uppercase font-bold tracking-wider">Check-in</span>
              <span className="font-semibold text-ink">{reservation.checkIn}</span>
            </div>
            <div>
              <span className="text-muted block text-[10px] uppercase font-bold tracking-wider">Check-out</span>
              <span className="font-semibold text-ink">{reservation.checkOut}</span>
            </div>
          </div>

          <div className="pt-2">
            <PriceBreakdown
              nightlyRate={breakdown?.rate_per_night ?? reservation.nightlyRate}
              nights={breakdown?.nights ?? reservation.nights}
              fees={displayFees}
              taxes={displayTaxes}
              total={displayTotal}
            />
          </div>

          <div className="pt-2 border-t border-line">
            <CancellationPolicy checkIn={reservation.checkIn} total={displayTotal} />
          </div>
        </aside>
      </div>
    </main>
  );
}

function CheckoutRouter() {
  const searchParams = useSearchParams();
  const reservationId = searchParams.get('reservationId') || '';
  if (!reservationId) {
    return (
      <main className="max-w-xl mx-auto px-4 py-16 text-center space-y-4">
        <p role="alert" className="rounded-control bg-danger-soft border border-danger/20 p-4 text-sm text-danger">
          Missing reservation ID. Please select a room first.
        </p>
        <Link
          href="/hotels"
          className="inline-flex items-center gap-2 bg-ink text-white font-bold text-sm px-5 py-2.5 rounded-control"
        >
          Browse hotels
        </Link>
      </main>
    );
  }
  return <CheckoutContent key={reservationId} reservationId={reservationId} />;
}

export default function CheckoutPage() {
  return (
    <RequireAuth>
      <ArchitecturalFrame step="02" railLabel="SECURE CHECKOUT">
        <Suspense fallback={<div className="p-12 text-center text-muted">Loading checkout…</div>}>
          <CheckoutRouter />
        </Suspense>
      </ArchitecturalFrame>
    </RequireAuth>
  );
}