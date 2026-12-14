// web/src/features/portfolio/components/AccountLinkReconciler.tsx
//
// CSV import and the live SnapTrade connection are two independent streams for
// the same real-world account. The matcher proposes a pairing; this surface is
// where the user accepts it and picks which side the portfolio presents.
//
// Nothing is deleted. Confirming only hides the non-primary side from the read
// models; both event streams keep updating.

'use client';

import { useState } from 'react';
import { ArrowLeftRight, ChevronDown, GitMerge, Link2, Loader2, X } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useAccountLinks } from '../hooks/usePortfolio';
import type { AccountLink, AccountLinkSide } from '../types/portfolio.types';

function pct(value: unknown): number | null {
    const n = typeof value === 'number' ? value : Number(value);
    if (!Number.isFinite(n)) return null;
    return Math.round(n * 100);
}

function evidenceLine(link: AccountLink): string {
    const holdings = pct(link.evidence?.holdings_overlap);
    const txns = pct(link.evidence?.transaction_overlap);
    const parts: string[] = [];
    if (holdings != null) parts.push(`${holdings}% holdings overlap`);
    if (txns != null) parts.push(`${txns}% transaction overlap`);
    if (parts.length === 0) {
        return link.match_method === 'identity'
            ? 'Account identifiers match'
            : 'Matching account type and holdings';
    }
    return parts.join(' · ');
}

function sideLabel(side: AccountLinkSide, link: AccountLink): string {
    return side === 'live'
        ? link.live_account?.account_name ?? 'Live account'
        : link.csv_account?.account_name ?? 'CSV import';
}

function SuggestedLink({
    link,
    busy,
    onConfirm,
    onReject,
}: {
    link: AccountLink;
    busy: boolean;
    onConfirm: (side: AccountLinkSide) => void;
    onReject: () => void;
}) {
    return (
        <div
            className="glass-card border-white/10 p-4"
            data-testid="account-link-suggestion"
            data-link-id={link.link_id}
        >
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                    <div className="mt-0.5 flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500/10 ring-1 ring-indigo-400/20">
                        <GitMerge className="h-4 w-4 text-indigo-300" />
                    </div>
                    <div className="min-w-0">
                        <p className="flex flex-wrap items-center gap-2 text-sm font-bold text-white">
                            Possible duplicate account
                            <Badge
                                variant="outline"
                                className={
                                    link.evidence?.confidence === 'strong'
                                        ? 'border-emerald-500/25 bg-emerald-500/10 text-[10px] text-emerald-300'
                                        : 'border-amber-500/25 bg-amber-500/10 text-[10px] text-amber-300'
                                }
                            >
                                {link.evidence?.confidence === 'strong'
                                    ? 'Strong match'
                                    : 'Possible match'}
                            </Badge>
                        </p>
                        <p className="mt-1 text-sm text-white/60">
                            <span className="text-white/85">
                                {link.csv_account?.account_name ?? 'CSV import'}
                            </span>
                            {' and '}
                            <span className="text-white/85">
                                {link.live_account?.account_name ?? 'live account'}
                            </span>{' '}
                            look like the same account.
                        </p>
                        <p className="mt-1 text-[11px] text-white/35">
                            {evidenceLine(link)}. Both data streams stay intact;
                            only one card is shown.
                        </p>
                    </div>
                </div>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2">
                <Button
                    type="button"
                    size="sm"
                    className="bg-indigo-500/15 text-indigo-200 ring-1 ring-indigo-400/25 hover:bg-indigo-500/25"
                    disabled={busy}
                    onClick={() => onConfirm('live')}
                    data-testid="account-link-use-live"
                >
                    {busy ? (
                        <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                    ) : (
                        <ArrowLeftRight className="mr-2 h-3.5 w-3.5" />
                    )}
                    Use live SnapTrade
                </Button>
                <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="glass-button-secondary"
                    disabled={busy}
                    onClick={() => onConfirm('csv')}
                    data-testid="account-link-use-csv"
                >
                    Use CSV import
                </Button>
                <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="text-white/40 hover:text-rose-300"
                    disabled={busy}
                    onClick={onReject}
                    data-testid="account-link-reject"
                >
                    <X className="mr-1.5 h-3.5 w-3.5" />
                    Not the same
                </Button>
            </div>
        </div>
    );
}

function ConfirmedLink({
    link,
    busy,
    onSwitch,
}: {
    link: AccountLink;
    busy: boolean;
    onSwitch: (side: AccountLinkSide) => void;
}) {
    const showing = link.primary_side;
    const other: AccountLinkSide = showing === 'live' ? 'csv' : 'live';
    return (
        <div
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2"
            data-testid="account-link-confirmed"
        >
            <div className="min-w-0 text-xs text-white/70">
                <span className="text-white/90">{sideLabel(showing, link)}</span>
                <span className="text-white/50"> is shown · </span>
                <span className="line-through decoration-white/30">
                    {sideLabel(other, link)}
                </span>
                <span className="text-white/50"> is kept for history</span>
            </div>
            <div className="flex items-center gap-2">
                <Badge
                    variant="outline"
                    className="border-emerald-500/20 bg-emerald-500/10 text-[10px] text-emerald-300"
                >
                    Linked
                </Badge>
                <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="h-7 px-2 text-[11px] text-white/60 hover:text-white/90"
                    disabled={busy}
                    onClick={() => onSwitch(other)}
                    data-testid="account-link-switch-source"
                >
                    {busy && <Loader2 className="mr-1.5 h-3 w-3 animate-spin" />}
                    Show {other === 'live' ? 'live' : 'CSV'}
                </Button>
            </div>
        </div>
    );
}

export function AccountLinkReconciler() {
    const { links, confirm, reject, setPrimary } = useAccountLinks();
    const [showConfirmed, setShowConfirmed] = useState(false);

    if (links.isLoading || links.isError) return null;

    const all = links.data ?? [];
    const suggested = all.filter((link) => link.status === 'suggested');
    const confirmed = all.filter((link) => link.status === 'confirmed');
    if (suggested.length === 0 && confirmed.length === 0) return null;

    return (
        <div className="space-y-3" data-testid="account-link-reconciler">
            {suggested.map((link) => (
                <SuggestedLink
                    key={link.link_id}
                    link={link}
                    busy={confirm.isPending || reject.isPending}
                    onConfirm={(side) =>
                        confirm.mutate({ linkId: link.link_id, primarySide: side })
                    }
                    onReject={() => reject.mutate(link.link_id)}
                />
            ))}
            {confirmed.length > 0 && (
                <div className="rounded-lg border border-white/5 bg-white/[0.02]">
                    <Button
                        type="button"
                        variant="ghost"
                        className="flex h-auto w-full items-center justify-between gap-3 px-3 py-2 text-left hover:bg-white/[0.04]"
                        aria-expanded={showConfirmed}
                        aria-controls="confirmed-account-links"
                        aria-label={`${confirmed.length} CSV account${
                            confirmed.length === 1 ? '' : 's'
                        } linked to live history. Review`}
                        onClick={() => setShowConfirmed((open) => !open)}
                    >
                        <span className="flex min-w-0 flex-1 items-center gap-2 text-xs text-white/70">
                            <Link2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                            <span className="truncate">
                                {confirmed.length} CSV account
                                {confirmed.length === 1 ? '' : 's'} linked
                                <span className="hidden sm:inline"> to live history</span>
                            </span>
                        </span>
                        <span className="flex shrink-0 items-center gap-1.5 text-[11px] text-white/60">
                            Review
                            <ChevronDown
                                className={cn(
                                    'h-3.5 w-3.5 transition-transform',
                                    showConfirmed && 'rotate-180'
                                )}
                                aria-hidden="true"
                            />
                        </span>
                    </Button>
                    {showConfirmed && (
                        <div
                            id="confirmed-account-links"
                            className="space-y-2 border-t border-white/5 p-2"
                        >
                            {confirmed.map((link) => (
                                <ConfirmedLink
                                    key={link.link_id}
                                    link={link}
                                    busy={setPrimary.isPending}
                                    onSwitch={(side) =>
                                        setPrimary.mutate({
                                            linkId: link.link_id,
                                            primarySide: side,
                                        })
                                    }
                                />
                            ))}
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}
