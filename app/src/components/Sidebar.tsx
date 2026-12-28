import { useCardFallbackNotice, useCardRestart } from '@/lib/hooks/useGpuSetup';
import { Link, useMatchRoute } from '@tanstack/react-router';
import {
  AudioLines,
  Box,
  Captions,
  ListChecks,
  type LucideIcon,
  Mic,
  Settings,
  Volume2,
  Wand2,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ReadinessStatusButton } from '@/components/Readiness/ReadinessStatusButton';
import { RoundLogo } from '@/components/RoundLogo';
import { TOP_SAFE_AREA_BLEED } from '@/lib/constants/ui';
import { cn } from '@/lib/utils/cn';
import { usePlatform } from '@/platform/PlatformContext';
import type { UpdateStatus } from '@/platform/types';

interface SidebarProps {
  isMacOS?: boolean;
}

const tabs: Array<{
  id: string;
  path: string;
  icon: LucideIcon;
  labelKey: string;
  /** Not needed to make a character speak: folded under « More ». */
  extra?: boolean;
}> = [
  { id: 'main', path: '/', icon: Volume2, labelKey: 'nav.generate' },
  { id: 'stories', path: '/stories', icon: AudioLines, labelKey: 'nav.stories', extra: true },
  { id: 'captures', path: '/captures', icon: Captions, labelKey: 'nav.captures', extra: true },
  { id: 'lines', path: '/lines', icon: ListChecks, labelKey: 'nav.lines' },
  { id: 'voices', path: '/voices', icon: Mic, labelKey: 'nav.voices' },
  { id: 'effects', path: '/effects', icon: Wand2, labelKey: 'nav.effects', extra: true },
  { id: 'models', path: '/models', icon: Box, labelKey: 'nav.models' },
  { id: 'settings', path: '/settings', icon: Settings, labelKey: 'nav.settings' },
];

export function Sidebar({ isMacOS }: SidebarProps) {
  const { t } = useTranslation();
  useCardFallbackNotice();
  useCardRestart(); // the engine may end its download after the setup was left
  const matchRoute = useMatchRoute();
  const platform = usePlatform();

  const [updateStatus, setUpdateStatus] = useState<UpdateStatus>(platform.updater.getStatus());
  useEffect(() => platform.updater.subscribe(setUpdateStatus), [platform.updater]);

  const link = (tab: (typeof tabs)[number]) => {
    const Icon = tab.icon;
    const isActive = !!matchRoute({ to: tab.path, fuzzy: tab.path !== '/' });
    return (
      <Link
        key={tab.id}
        to={tab.path}
        aria-current={isActive ? 'page' : undefined}
        className={cn(
          'flex min-h-11 items-center gap-2 px-2 py-2 text-[11px] font-extrabold uppercase min-[1000px]:gap-2.5 min-[1000px]:px-4 min-[1000px]:text-[13px] min-[1000px]:tracking-wide focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-ring',
          isActive
            ? 'on-accent bg-accent text-accent-foreground'
            : 'text-foreground hover:bg-popover hover:text-accent',
        )}
      >
        <Icon aria-hidden className="h-4 w-4 shrink-0" />
        {t(tab.labelKey)}
      </Link>
    );
  };

  return (
    <div
      className={cn(
        'relative flex shrink-0 w-30 whitespace-nowrap min-[1000px]:w-40 flex-col gap-4 overflow-y-auto border-r bg-sidebar py-4',
        TOP_SAFE_AREA_BLEED,
        isMacOS && 'pt-14',
      )}
    >
      <div className="flex flex-col items-center gap-2 px-2">
        <RoundLogo />
        <span className="font-display text-sm text-white">Voix Studio</span>
      </div>
      <nav aria-label={t('nav.label')} className="flex flex-col">
        {tabs.filter((tab) => !tab.extra).map(link)}
        <details
          open={tabs.some((tab) => tab.extra && matchRoute({ to: tab.path, fuzzy: true }))}
          className="mt-2"
        >
          <summary className="cursor-pointer px-2 py-2 text-[11px] font-extrabold uppercase min-[1000px]:px-4 min-[1000px]:text-[13px] min-[1000px]:tracking-wide text-muted-foreground hover:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
            {t('nav.more')}
          </summary>
          {tabs.filter((tab) => tab.extra).map(link)}
        </details>
      </nav>

      {/* Version */}
      <div className="mt-auto flex flex-col items-center gap-1.5">
        <ReadinessStatusButton />
        {updateStatus.available && (
          <Link
            to="/settings"
            className="rounded-md border border-input px-2 py-0.5 text-sm font-semibold"
          >
            {t('nav.updateBadge')}
          </Link>
        )}
      </div>
    </div>
  );
}
