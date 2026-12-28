import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import type { HistoryResponse } from '@/lib/api/types';
import { useGpuSetup } from '@/lib/hooks/useGpuSetup';

/** A sound being made: which step, for how long, how long it took on our test PC, and a way out. */
export function Waiting({
  sound,
  startedAt,
  onCancel,
  cancelling,
}: {
  sound?: HistoryResponse;
  startedAt: number;
  onCancel: () => void;
  cancelling: boolean;
}) {
  const { t } = useTranslation();
  const setup = useGpuSetup().data;
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const queue = sound?.queue_position ?? 0;
  const step = cancelling
    ? t('studio.waiting.cancelling')
    : queue > 0
      ? t('studio.waiting.queued', { count: queue })
      : sound?.status === 'loading_model'
        ? t('studio.waiting.loading')
        : t('studio.waiting.speaking');
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1">
          <p role="status" className="font-semibold">
            {step}
          </p>
          <p className="text-sm text-muted-foreground tabular-nums">
            {t('studio.waiting.elapsed', {
              seconds: Math.max(0, Math.round((now - startedAt) / 1000)),
            })}
            {setup &&
              `. ${t('studio.waiting.usual', { seconds: setup.active ? setup.seconds_with_card : setup.seconds_without })}`}
          </p>
        </div>
        <Button variant="outline" onClick={onCancel} disabled={cancelling}>
          {t('common.cancel')}
        </Button>
      </div>
      {/* the engine gives no percentage: the bar only says that it is working */}
      <div
        role="progressbar"
        aria-label={step}
        className="h-1 overflow-hidden rounded-md bg-input/40"
      >
        <div className="working-bar h-full w-1/3 bg-sound" />
      </div>
    </div>
  );
}
