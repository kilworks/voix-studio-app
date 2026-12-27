import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import { useGpuSetup } from '@/lib/hooks/useGpuSetup';
import { usePlatform } from '@/platform/PlatformContext';
import { useServerStore } from '@/stores/serverStore';

/**
 * Tells someone with an NVIDIA card that the graphics engine is one file away, and someone without one
 * what to expect. The engine never comes from the internet: only the pack made with this build.
 */
export function GpuSetupCard() {
  const { t } = useTranslation();
  const serverUrl = useServerStore((state) => state.serverUrl);
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [status, setStatus] = useState<'idle' | 'busy' | 'restart' | 'failed'>('idle');
  const [fault, setFault] = useState<{ code: string; part: string } | null>(null);
  const { data } = useGpuSetup();
  const platform = usePlatform();
  if (!data) return null;

  const install = async (files?: File[]) => {
    setStatus('busy');
    setFault(null);
    let body: FormData | undefined;
    if (files?.length) {
      body = new FormData();
      for (const file of files) body.append('file', file);
    }
    const url = `${serverUrl}/backend/cuda/${body ? 'import' : 'import-found'}`;
    const response = await fetch(url, { method: 'POST', body }).catch(() => null);
    const detail = response && !response.ok ? (await response.json().catch(() => null))?.detail : null;
    if (detail?.code) setFault(detail);
    setStatus(response?.ok ? 'restart' : detail?.code ? 'idle' : 'failed');
    client.invalidateQueries({ queryKey: ['gpu-setup'] });
  };
  const values = { name: data.nvidia?.name, fast: data.seconds_with_card, slow: data.seconds_without };

  return (
    <section className="rounded-lg border border-accent/50 p-4 text-sm space-y-2" aria-label={t('gpuSetup.title')}>
      <h3 className="font-semibold">{t('gpuSetup.title')}</h3>
      {!data.nvidia ? (
        <p>{t('gpuSetup.none', values)}</p>
      ) : data.unsupported ? (
        <p>{t('gpuSetup.unsupported', values)}</p>
      ) : data.too_small && !data.installed ? (
        <p>{t('gpuSetup.small', values)}</p>
      ) : data.active ? (
        <p>{t('gpuSetup.active', values)}</p>
      ) : data.installed && status === 'idle' ? (
        <>
          <p>{t('gpuSetup.waiting')}</p>
          {/* also the way back from « switch to the processor », which is remembered */}
          {platform.metadata.isTauri && (
            <Button
              size="sm"
              onClick={async () => {
                setStatus('busy');
                try {
                  await platform.lifecycle.setBackendOverride(null);
                  await platform.lifecycle.restartServer();
                  setStatus('idle');
                } catch {
                  setStatus('failed');
                }
                client.invalidateQueries();
              }}
            >
              {t('gpuSetup.use')}
            </Button>
          )}
        </>
      ) : (
        <>
          {data.outdated && <p className="text-destructive">{t('gpuSetup.outdated')}</p>}
          <p>{t('gpuSetup.found', values)}</p>
          {data.pack && <p className="text-muted-foreground break-all">{t('gpuSetup.here', { path: data.pack })}</p>}
          {(fault ?? data.pack_problem) && (
            <p role="alert" className="text-destructive">
              {t(`gpuSetup.fault.${(fault ?? data.pack_problem)?.code}`, { part: (fault ?? data.pack_problem)?.part })}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {data.pack && (
              <Button size="sm" disabled={status === 'busy' || !!data.pack_problem} onClick={() => install()}>
                {t('gpuSetup.install')}
              </Button>
            )}
            <input
              ref={input}
              type="file"
              multiple
              className="hidden"
              onChange={(e) => {
                if (e.target.files?.length) install([...e.target.files]);
                e.target.value = '';
              }}
            />
            <Button
              size="sm"
              variant={data.pack ? 'outline' : 'default'}
              disabled={status === 'busy'}
              onClick={() => input.current?.click()}
            >
              {t('gpuSetup.choose')}
            </Button>
          </div>
        </>
      )}
      <p role="status">{status === 'idle' ? '' : t(`gpuSetup.${status}`)}</p>
    </section>
  );
}
