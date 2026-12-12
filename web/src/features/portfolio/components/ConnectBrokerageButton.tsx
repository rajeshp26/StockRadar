// web/src/features/portfolio/components/ConnectBrokerageButton.tsx
'use client';

import { Link2, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useToast } from '@/hooks/use-toast';
import { useConnectSnapTrade, useReconnectSnapTrade } from '../hooks/useSnapTrade';
import { cn } from '@/lib/utils';

interface ConnectBrokerageButtonProps {
    /**
     * When set, the portal opens in update mode for this existing connection
     * (repair a degraded/errored link) instead of creating a new one.
     */
    reconnectConnectionId?: number;
    label?: string;
    variant?: 'default' | 'outline' | 'secondary';
    className?: string;
    size?: 'default' | 'sm' | 'lg';
    disabled?: boolean;
}

/**
 * The one place that starts a brokerage portal session.
 *
 * The portal is a full-page vendor hand-off (the Plaid Link pattern): the
 * browser leaves the app and comes back through the backend callback, which
 * is the authoritative completion point. No popup, no window.opener trust.
 */
export function ConnectBrokerageButton({
    reconnectConnectionId,
    label,
    variant = 'outline',
    className,
    size = 'default',
    disabled,
}: ConnectBrokerageButtonProps) {
    const { toast } = useToast();
    const connect = useConnectSnapTrade();
    const reconnect = useReconnectSnapTrade();

    const isReconnect = typeof reconnectConnectionId === 'number';
    const isPending = connect.isPending || reconnect.isPending;

    const handleClick = async () => {
        try {
            const result = isReconnect
                ? await reconnect.mutateAsync(reconnectConnectionId!)
                : await connect.mutateAsync(undefined);

            if (result.success && result.redirect_uri) {
                // Full-page hand-off; the vendor returns to the backend
                // callback, which redirects the browser back into the app.
                window.location.assign(result.redirect_uri);
                return;
            }

            toast({
                title: isReconnect ? 'Reconnect Failed' : 'Connection Failed',
                description:
                    result.error ||
                    'SnapTrade did not return a portal link. Please try again.',
                variant: 'destructive',
            });
        } catch (error) {
            toast({
                title: isReconnect ? 'Reconnect Failed' : 'Connection Failed',
                description:
                    error instanceof Error
                        ? error.message
                        : 'Could not reach the brokerage service.',
                variant: 'destructive',
            });
        }
    };

    return (
        <Button
            type="button"
            variant={variant}
            size={size}
            className={cn(variant === 'outline' && 'glass-button-secondary', variant === 'default' && 'glass-button', className)}
            onClick={handleClick}
            disabled={disabled || isPending}
            data-testid="snaptrade-connect"
        >
            {isPending ? (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            ) : (
                <Link2 className="mr-2 h-4 w-4" />
            )}
            {isPending
                ? 'Opening portal…'
                : label ?? (isReconnect ? 'Reconnect' : 'Connect Brokerage')}
        </Button>
    );
}
