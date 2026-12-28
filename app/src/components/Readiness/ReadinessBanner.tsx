import { useMatchRoute } from '@tanstack/react-router';
import { AlertCircle, Download, Loader2, RotateCw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import { Progress } from '@/components/ui/progress';
import type { CapabilityId, CapabilityReadiness } from '@/lib/api/types';
import { isCapabilityUsable, useReadiness, useReadinessDownload } from '@/lib/hooks/useReadiness';
import { useServerHealth } from '@/lib/hooks/useServer';
import { useCaptureSettings } from '@/lib/hooks/useSettings';
import { cn } from '@/lib/utils/cn';

/** The button that brings what is missing, where the person is. While it comes, how far it is. */
export function GetCapability({ capability }: { capability: CapabilityReadiness }) {
  const { t } = useTranslation();
  const download = useReadinessDownload();
  if (capability.state === 'downloading' || download.isPending) {
    if (capability.waiting) return null;
    return (
      <span className="flex items-center gap-2">
        <Progress value={capability.progress ?? 0} className="h-1.5 w-32" />
        <span className="w-10 text-right text-xs tabular-nums text-muted-foreground">
          {capability.progress != null ? `${Math.round(capability.progress)}%` : ''}
        </span>
      </span>
    );
  }
  const retry = capability.fix === 'retry';
  if (!retry && capability.fix !== 'download') return null;
  return (
    <>
      <Button type="button" size="sm" onClick={() => download.mutate(capability)}>
        {retry ? <RotateCw /> : <Download />}
        {t(retry ? 'readiness.actions.retry' : 'readiness.actions.download')}
        {!retry && capability.size_mb ? ` (${(capability.size_mb / 1000).toFixed(1)} GB)` : ''}
      </Button>
      {download.isError && (
        <span className="w-full text-xs text-destructive">{(download.error as Error).message}</span>
      )}
    </>
  );
}

function CapabilityBanner({ capability }: { capability: CapabilityReadiness }) {
  const { t } = useTranslation();
  const isError = capability.state === 'error';
  const isDownloading = capability.state === 'downloading';

  return (
    <output
      className={cn(
        'mb-4 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border px-4 py-2.5 text-sm',
        isError ? 'border-destructive/40 bg-destructive/5' : 'border-input bg-card',
      )}
    >
      {isDownloading ? (
        <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />
      ) : (
        <AlertCircle
          className={cn('h-4 w-4 shrink-0', isError ? 'text-destructive' : 'text-foreground')}
        />
      )}
      <span className="min-w-0 flex-1">
        {isDownloading
          ? t(capability.waiting ? 'readiness.banner.waiting' : 'readiness.banner.downloading', {
              capability: t(`readiness.capability.${capability.id}`),
              model: capability.display_name,
            })
          : t(`readiness.reason.${capability.state}`, {
              capability: t(`readiness.capability.${capability.id}`),
              model: capability.display_name,
              size: capability.size_mb ? ` (${(capability.size_mb / 1000).toFixed(1)} GB)` : '',
            })}
      </span>
      <GetCapability capability={capability} />
    </output>
  );
}

/**
 * Top-of-page banner for the capabilities a page needs. Shows one row per
 * capability that can't be used yet, turns into inline progress while its
 * model downloads, and disappears once it is ready.
 */
export function ReadinessBanner({ capabilities }: { capabilities: CapabilityId[] }) {
  const { isError: serverDown } = useServerHealth();
  const readiness = useReadiness();
  if (serverDown || !readiness.data) return null;

  const seen = new Set<string>();
  const blocked = capabilities
    .map((id) => readiness.get(id))
    .filter((c): c is CapabilityReadiness => !!c && !isCapabilityUsable(c))
    .filter((c) => {
      const key = c.model_name ?? c.id;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });

  if (!blocked.length) return null;
  return (
    <div className="pt-4">
      {blocked.map((capability) => (
        <CapabilityBanner key={capability.id} capability={capability} />
      ))}
    </div>
  );
}

/** The banner for whatever the current page needs. */
export function PageReadinessBanner() {
  const matchRoute = useMatchRoute();
  const { settings } = useCaptureSettings();

  // the main screen says it, with the button, next to Generate
  if (matchRoute({ to: '/stories', fuzzy: true })) {
    return <ReadinessBanner capabilities={['speech']} />;
  }
  if (matchRoute({ to: '/captures', fuzzy: true })) {
    const autoRefine = settings?.auto_refine ?? true;
    return (
      <ReadinessBanner capabilities={autoRefine ? ['dictation', 'writing_help'] : ['dictation']} />
    );
  }
  return null;
}
