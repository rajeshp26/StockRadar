'use client';

import { useRef } from 'react';
import type { KeyboardEvent } from 'react';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { TAB_DEFINITIONS, type TabId } from '../types/portfolio.types';
import {
    LayoutDashboard,
    DollarSign,
    Receipt,
    Shield,
    Link2,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

const ICON_MAP: Record<string, LucideIcon> = {
    LayoutDashboard,
    DollarSign,
    Receipt,
    Shield,
    Link2,
};

interface TabBarProps {
    activeTab: TabId;
    onTabChange: (tab: TabId) => void;
    showTransactions?: boolean;
}

export function TabBar({ activeTab, onTabChange, showTransactions = true }: TabBarProps) {
    const visibleTabs = showTransactions
        ? TAB_DEFINITIONS
        : TAB_DEFINITIONS.filter((t) => t.id !== 'transactions');
    const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

    const focusTab = (index: number) => {
        const count = visibleTabs.length;
        if (count === 0) return;
        const nextIndex = (index + count) % count;
        tabRefs.current[nextIndex]?.focus();
        onTabChange(visibleTabs[nextIndex].id);
    };

    const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
        switch (event.key) {
            case 'ArrowRight':
                event.preventDefault();
                focusTab(index + 1);
                break;
            case 'ArrowLeft':
                event.preventDefault();
                focusTab(index - 1);
                break;
            case 'Home':
                event.preventDefault();
                focusTab(0);
                break;
            case 'End':
                event.preventDefault();
                focusTab(visibleTabs.length - 1);
                break;
            default:
                break;
        }
    };

    return (
        <div
            role="tablist"
            aria-label="Portfolio sections"
            className="no-scrollbar flex items-center gap-1 overflow-x-auto border-b border-white/10"
        >
            {visibleTabs.map((tab, index) => {
                const Icon = ICON_MAP[tab.icon] || LayoutDashboard;
                const isActive = activeTab === tab.id;

                return (
                    <Button
                        key={tab.id}
                        ref={(element) => {
                            tabRefs.current[index] = element;
                        }}
                        type="button"
                        variant="ghost"
                        role="tab"
                        id={`portfolio-tab-${tab.id}`}
                        aria-selected={isActive}
                        aria-controls={`portfolio-panel-${tab.id}`}
                        tabIndex={isActive ? 0 : -1}
                        onClick={() => onTabChange(tab.id)}
                        onKeyDown={(event) => handleKeyDown(event, index)}
                        className={cn(
                            '-mb-px h-auto rounded-none border-b-2 border-transparent bg-transparent px-4 py-3 text-xs font-bold transition-colors hover:bg-transparent',
                            isActive
                                ? 'text-blue-400 border-blue-400 hover:text-blue-300'
                                : 'text-white/60 hover:text-white/90 hover:border-white/20'
                        )}
                    >
                        <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                        {tab.label}
                    </Button>
                );
            })}
        </div>
    );
}
