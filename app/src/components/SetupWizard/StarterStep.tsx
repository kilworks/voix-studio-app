import { AlertCircle, Loader2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { LargeModelNote } from '@/components/Generation/LargeModelNote';
import { EngineDownload, EngineTerms, GpuSetupCard } from '@/components/ServerTab/GpuSetupCard';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Progress } from '@/components/ui/progress';
import type { SetupCheck, SetupTier, SetupTierId } from '@/lib/api/types';
import { type GpuEngine, useCardRestart, useGpuSetup } from '@/lib/hooks/useGpuSetup';
import { cn } from '@/lib/utils/cn';
import { downloadMinutes, formatBytes, formatDuration, formatMegabytes } from './format';
import type { StarterDownloadState } from './useStarterDownload';

interface StarterStepProps {
  check: SetupCheck;
  selected: SetupTierId | null;
  onSelect: (tier: SetupTierId) => void;
  download: StarterDownloadState;
  /** What is left to download for the graphics card, or null: nothing to offer. */
  engineMb: number | null;
  withCard: boolean;
  onCard: (withCard: boolean) => void;
}

/** What suits this PC, chosen for the person. The other choices stay folded. */
export function StarterStep({
  check,
  selected,
  onSelect,
  download,
  engineMb,
  withCard,
  onCard,
}: StarterStepProps) {
  const { t } = useTranslation();
  const gpu = useGpuSetup().data;
  const card = (tier: SetupTier) => (
    <TierCard
      key={tier.id}
      tier={tier}
      freeMb={check.disk_free_mb}
      recommended={tier.id === check.recommended_tier}
      selected={tier.id === selected}
      onSelect={() => onSelect(tier.id)}
    />
  );
  const shown = check.recommended_tier ?? check.tiers[0]?.id;
  const others = check.tiers.filter((tier) => tier.id !== shown);
  const advised = check.tiers.find((tier) => tier.id === shown);
  const offer = engineMb !== null && gpu?.nvidia && gpu.engine ? gpu : null;
  const choose = (card: boolean) => {
    onCard(card);
    if (shown) onSelect(shown);
  };

  return (
    <div className="space-y-4">
      {advised && offer ? (
        <>
          <TierCard
            tier={{ ...advised, remaining_mb: advised.remaining_mb + (engineMb ?? 0), ready: false }}
            freeMb={check.disk_free_mb}
            recommended
            selected={selected === shown && withCard}
            onSelect={() => choose(true)}
            title={t('setup.card.with')}
            summary={t('setup.card.withSummary', {
              name: offer.nvidia?.name,
              fast: offer.seconds_with_card,
              slow: offer.seconds_without,
              installed: formatMegabytes(advised.total_mb + (offer.engine?.unpacked ?? 0) / 1e6),
            })}
          />
          <TierCard
            tier={advised}
            freeMb={check.disk_free_mb}
            recommended={false}
            selected={selected === shown && !withCard}
            onSelect={() => choose(false)}
            title={t('setup.card.without')}
            summary={t('setup.card.withoutSummary')}
          />
          {selected === shown && withCard && (
            <div className="text-xs">
              <EngineTerms />
            </div>
          )}
        </>
      ) : (
        advised && card(advised)
      )}
      <LargeModelNote
        large={check.tiers.some((tier) => tier.id === selected && tier.voice.model_size === '1.7B')}
      />
      {!offer &&
        gpu?.nvidia &&
        !gpu.active &&
        !gpu.engine?.stage &&
        gpu.card_usable &&
        gpu.pack_problem?.code !== 'no_engine' && (
          <details>
            <summary className="cursor-pointer rounded-md py-1 font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              {t('setup.starter.faster')}
            </summary>
            <div className="mt-2">
              <GpuSetupCard />
            </div>
          </details>
        )}
      {download.phase !== 'downloading' && !!others.length && (
        <details open={selected !== shown}>
          <summary className="cursor-pointer rounded-md py-1 font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            {t('setup.starter.others')}
          </summary>
          <div className="mt-2 grid gap-3">{others.map(card)}</div>
        </details>
      )}
    </div>
  );
}

/** The second half of the one button: the engine of the graphics card. The voices work without it. */
export function CardProgress({
  engine,
  start,
  restart,
}: {
  engine: GpuEngine;
  start: boolean;
  restart: ReturnType<typeof useCardRestart>;
}) {
  const { t } = useTranslation();
  if (restart.status === 'restarting')
    return (
      <p role="status" className="flex items-center gap-2 rounded-md border border-border/60 p-4 text-sm">
        <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
        {t('setup.card.restarting')}
      </p>
    );
  const ready = engine.stage === 'ready';
  return (
    <section
      aria-label={t('gpuSetup.title')}
      className="space-y-3 rounded-md border border-border/60 p-4 text-sm"
    >
      {ready && restart.status === 'restart' ? (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          <p className="w-full">{t('setup.card.notRestarted')}</p>
          <Button size="sm" onClick={() => void restart.restart()}>
            {t('setup.card.restart')}
          </Button>
          <DebugButton error={t('setup.card.notRestarted')} />
        </div>
      ) : ready ? (
        <p role="status">{t('setup.card.ready')}</p>
      ) : (
        <EngineDownload engine={engine} start={start} />
      )}
      <p className="text-muted-foreground">{t('setup.card.meanwhile')}</p>
    </section>
  );
}

/** The one download of the setup, the same on every step: where it stands, and the button that puts it right. */
export function StarterProgress({
  tier,
  download,
  onStart,
  onCancel,
  after = null,
}: {
  tier: SetupTier;
  download: StarterDownloadState;
  /** Absent where the main button of the page already does it. */
  onStart?: () => void;
  onCancel: () => void;
  /** Megabytes of the graphics engine, that come next. */
  after?: number | null;
}) {
  const { t } = useTranslation();
  if (download.phase === 'downloading')
    return (
      <div className="space-y-2 rounded-md border border-border/60 p-4">
        <div className="flex items-center justify-between gap-4 text-sm">
          <span className="font-medium">
            {download.currentModel
              ? t('setup.starter.downloading')
              : t('setup.starter.connecting')}
          </span>
          <Button variant="ghost" size="sm" onClick={onCancel}>
            {t('setup.actions.cancel')}
          </Button>
        </div>
        <Progress
          value={download.bytesTotal ? (download.bytesDone / download.bytesTotal) * 100 : 0}
          className="h-2"
        />
        <div className="flex flex-wrap gap-x-3 text-xs text-muted-foreground tabular-nums">
          <span>
            {t('setup.starter.progress', {
              percent: download.bytesTotal
                ? Math.floor((download.bytesDone / download.bytesTotal) * 100)
                : 0,
              done: formatBytes(download.bytesDone),
              total: formatBytes(download.bytesTotal),
            })}
          </span>
          {download.speed !== null && (
            <span>{t('setup.starter.speed', { speed: formatBytes(download.speed) })}</span>
          )}
          {download.eta !== null && (
            <span>{t('setup.starter.eta', { eta: formatDuration(download.eta) })}</span>
          )}
        </div>
        <p className="text-xs text-muted-foreground">
          {t('setup.starter.continueWhileDownloading')}
          {!!after && ` ${t('setup.card.after', { size: formatMegabytes(after) })}`}
        </p>
      </div>
    );
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-md border border-border/60 p-4 text-sm">
      {download.phase === 'error' && (
        <p role="alert" className="flex w-full items-start gap-2">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
          <span className="min-w-0 break-words">
            {t('setup.starter.downloadFailed')} {download.error}
          </span>
        </p>
      )}
      {download.phase !== 'error' && <p className="flex-1">{t('setup.starter.missing')}</p>}
      {onStart && (
        <Button size="sm" onClick={onStart}>
          {download.phase === 'error'
            ? t('setup.actions.resume')
            : t('setup.actions.download', { size: formatMegabytes(tier.remaining_mb) })}
        </Button>
      )}
      {download.phase === 'error' && <DebugButton error={download.error ?? undefined} />}
    </div>
  );
}

function TierCard({
  tier,
  freeMb,
  recommended,
  selected,
  onSelect,
  title,
  summary,
}: {
  tier: SetupTier;
  freeMb: number | null;
  recommended: boolean;
  selected: boolean;
  onSelect: () => void;
  title?: string;
  summary?: string;
}) {
  const { t } = useTranslation();
  const disabled = tier.disabled_reason !== null;

  let note: string;
  if (tier.disabled_reason === 'disk') {
    note = t('setup.starter.needsDisk', {
      needed: formatMegabytes(tier.remaining_mb),
      free: formatMegabytes(freeMb ?? 0),
    });
  } else if (tier.disabled_reason === 'offline') {
    note = t('setup.starter.needsNetwork');
  } else if (tier.disabled_reason === 'unavailable') {
    note = tier.unavailable_reason ?? t('setup.starter.unavailable');
  } else if (tier.ready) {
    note = t('setup.starter.alreadyDownloaded');
  } else {
    note = t('setup.starter.totalDownload', {
      size: formatMegabytes(tier.remaining_mb),
      count: downloadMinutes(tier.remaining_mb),
    });
  }

  return (
    <button
      type="button"
      aria-pressed={selected}
      disabled={disabled}
      onClick={onSelect}
      className={cn(
        'w-full rounded-md border p-4 text-left transition-colors',
        selected
          ? 'border-accent bg-accent/5 shadow-[0_0_0_1px_hsl(var(--accent)/0.4)]'
          : 'border-border/60 hover:bg-muted/40',
        disabled && 'cursor-not-allowed opacity-50 hover:bg-transparent',
      )}
    >
      <div className="flex items-start gap-3">
        <span
          className={cn(
            'mt-1 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border',
            selected ? 'border-accent' : 'border-muted-foreground/40',
          )}
        >
          {selected && <span className="h-2 w-2 rounded-full bg-accent" />}
        </span>
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{title ?? t(`setup.starter.tiers.${tier.id}.name`)}</span>
            {recommended && (
              <Badge className="h-5 rounded-full border-accent/40 bg-accent/10 px-2 text-[11px] font-medium text-accent hover:bg-accent/10">
                {t('setup.starter.recommended')}
              </Badge>
            )}
            <span className="ml-auto text-xs text-muted-foreground tabular-nums">{note}</span>
          </div>
          <p className="text-sm text-muted-foreground">
            {summary ?? t(`setup.starter.tiers.${tier.id}.summary`)}
          </p>
          {tier.voice.name && (
            <p className="text-xs text-muted-foreground">
              {t('setup.starter.voice', { name: tier.voice.name })}
            </p>
          )}
        </div>
      </div>
    </button>
  );
}
