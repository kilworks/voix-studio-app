import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { Button } from '@/components/ui/button';
import { Progress } from '@/components/ui/progress';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { apiClient } from '@/lib/api/client';
import { type GpuEngine, type GpuSetup, useCardRestart, useGpuSetup } from '@/lib/hooks/useGpuSetup';
import { usePlatform } from '@/platform/PlatformContext';
import { useServerStore } from '@/stores/serverStore';
import { useUIStore } from '@/stores/uiStore';

const CHOICES = ['auto', 'cuda', 'cpu'] as const;

/**
 * Tells someone with an NVIDIA card that the graphics engine is one click away, and someone without one
 * what to expect. The engine is PyTorch from pytorch.org, or the files made with a team build.
 * Then: what computes the voices, the model that fits, and how long a sentence really takes here.
 */
export function GpuSetupCard() {
  const { t } = useTranslation();
  const serverUrl = useServerStore((state) => state.serverUrl);
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [asked, setStatus] = useState<'idle' | 'busy' | 'restart' | 'failed'>('idle');
  const [fault, setFault] = useState<{ code: string; part: string } | null>(null);
  const { data } = useGpuSetup();
  const platform = usePlatform();
  const { status: restartStatus, restart: restartOnCard, justInstalled } = useCardRestart();
  const status = asked === 'idle' ? restartStatus : asked;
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
  const note = data.note_en;
  const values = { name: data.nvidia?.name, fast: data.seconds_with_card, slow: data.seconds_without };

  return (
    <section className="rounded-lg border border-accent/50 p-4 text-sm space-y-2" aria-label={t('gpuSetup.title')}>
      <h3 className="font-semibold">{t('gpuSetup.title')}</h3>
      {!data.nvidia ? (
        <p>
          {data.other_card && note
            ? `${data.other_card}. ${note} ${t('gpuSetup.slow', values)}`
            : t('gpuSetup.none', values)}
        </p>
      ) : !data.card_usable && !data.active ? (
        <p>
          {data.nvidia.name}. {note} {t('gpuSetup.slow', values)}
        </p>
      ) : data.active ? (
        <ActiveCard data={data} />
      ) : data.installed && (status === 'idle' || status === 'restarting') ? (
        <>
          <p>{t(justInstalled && !data.engine?.idle ? 'gpuSetup.engine.later' : 'gpuSetup.waiting')}</p>
          {/* also the way back from « switch to the processor », which is remembered */}
          {platform.metadata.isTauri && (
            <Button size="sm" disabled={status === 'restarting'} onClick={restartOnCard}>
              {t('gpuSetup.use')}
            </Button>
          )}
        </>
      ) : data.pack_problem?.code === 'no_engine' ? (
        <p>{t('gpuSetup.fault.no_engine', values)}</p>
      ) : (
        <>
          {data.outdated && <p className="text-destructive">{t('gpuSetup.outdated')}</p>}
          <p>{t('gpuSetup.found', values)}</p>
          {data.engine && <EngineDownload engine={data.engine} />}
          {data.pack && <p className="text-muted-foreground break-all">{t('gpuSetup.here', { path: data.pack })}</p>}
          {(fault ?? data.pack_problem) && (
            <p role="alert" className="text-destructive">
              {t(`gpuSetup.fault.${(fault ?? data.pack_problem)?.code}`, { part: (fault ?? data.pack_problem)?.part })}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {(fault ?? data.pack_problem) && <DebugButton />}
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
            {data.has_pack && (
              <Button
                size="sm"
                variant="outline"
                disabled={status === 'busy'}
                onClick={() => input.current?.click()}
              >
                {t('gpuSetup.choose')}
              </Button>
            )}
          </div>
        </>
      )}
      <p role="status">{status === 'idle' ? '' : t(`gpuSetup.${status}`)}</p>
      <SpeedTest data={data} />
    </section>
  );
}

const TERMS = [
  ['NVIDIA CUDA', 'https://docs.nvidia.com/cuda/eula/index.html'],
  ['NVIDIA cuDNN', 'https://docs.nvidia.com/cudnn/reference/eula.html'],
  ['PyTorch', 'https://github.com/pytorch/pytorch/blob/v2.11.0/LICENSE'],
];
const gigabytes = (bytes: number) => (bytes / 1e9).toFixed(1);

/** What the person accepts by downloading the engine: next to every button that does it. */
export function EngineTerms() {
  const { t } = useTranslation();
  return (
    <p className="text-muted-foreground">
      {t('gpuSetup.engine.terms')}{' '}
      {TERMS.map(([name, address], index) => (
        <span key={name}>
          {index > 0 && ', '}
          <a className="underline" href={address} target="_blank" rel="noopener noreferrer">
            {name}
          </a>
        </span>
      ))}
      .
    </p>
  );
}

/** One click: download, check, try on this card, restart. Any failure leaves the processor in charge. */
export function EngineDownload({ engine, start }: { engine: GpuEngine; start?: boolean }) {
  const { t } = useTranslation();
  const serverUrl = useServerStore((state) => state.serverUrl);
  const client = useQueryClient();
  const [refused, setRefused] = useState(false);
  const working = ['download', 'check', 'unpack', 'try'].includes(engine.stage ?? '');
  const received = Math.max(engine.done, engine.partial);
  const values = {
    done: gigabytes(received),
    size: gigabytes(engine.size),
    installed: gigabytes(engine.unpacked),
    missing: engine.gigabytes,
  };

  const ask = async (method: 'POST' | 'DELETE') => {
    setRefused(false);
    const response = await fetch(`${serverUrl}/backend/gpu-engine`, { method }).catch(() => null);
    setRefused(!response?.ok);
    client.invalidateQueries({ queryKey: ['gpu-setup'] });
  };

  // asked by a button elsewhere on the page, with the voices
  const waiting = !working && !engine.stage && !engine.stopped;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once per click
  useEffect(() => {
    if (start && waiting) void ask('POST');
  }, [start]);

  if (working) {
    return (
      <div className="space-y-2">
        <p role="status">{t(`gpuSetup.engine.${engine.stage}`, values)}</p>
        {engine.stage === 'download' && (
          <Progress
            className="h-2"
            value={(100 * received) / engine.size}
            aria-label={t('gpuSetup.engine.progress')}
          />
        )}
        <Button size="sm" variant="outline" onClick={() => ask('DELETE')}>
          {t('gpuSetup.engine.cancel')}
        </Button>
      </div>
    );
  }
  const problem = refused ? 'refused' : engine.stage === 'failed' ? engine.error : engine.stopped ? 'stopped' : null;
  // nothing is left of an engine that failed a second time; after a first installation, the file received is kept
  const deleted =
    engine.stage === 'failed' && ['library', 'refused'].includes(engine.error ?? '') && !engine.stopped && !engine.partial;
  return (
    <div className="space-y-2">
      {problem && (
        <>
          <p role="alert" className="text-destructive">
            {t(`gpuSetup.engine.fault.${problem}`, values)}
          </p>
          {deleted && <p>{t('gpuSetup.engine.deleted', values)}</p>}
          <DebugButton error={t(`gpuSetup.engine.fault.${problem}`, values)} />
        </>
      )}
      {!engine.stopped && <p>{t('gpuSetup.engine.size', values)}</p>}
      <EngineTerms />
      <Button size="sm" onClick={() => ask('POST')}>
        {t(engine.stopped ? 'gpuSetup.engine.again' : engine.partial ? 'gpuSetup.engine.resume' : 'gpuSetup.engine.start', values)}
      </Button>
    </div>
  );
}

/** The graphics engine is running: is the card really used, and the manual choice. */
function ActiveCard({ data }: { data: GpuSetup }) {
  const { t } = useTranslation();
  const serverUrl = useServerStore((state) => state.serverUrl);
  const client = useQueryClient();
  const [failed, setFailed] = useState(false);
  const values = { name: data.nvidia?.name };
  const known = ['out_of_memory', 'stopped', 'probe_oom', 'driver_missing', 'unsupported_arch'];

  const apply = async (change: () => Promise<unknown>) => {
    setFailed(false);
    await change().catch(() => setFailed(true));
    client.invalidateQueries();
  };
  const testCard = async () => {
    const response = await fetch(`${serverUrl}/system/accelerator/self-test`, { method: 'POST' });
    if (!response.ok) throw new Error(response.statusText);
  };

  return (
    <>
      {data.checking ? (
        <p>{t('gpuSetup.checking')}</p>
      ) : data.fallback ? (
        <div role="alert" className="space-y-2">
          <p className="text-destructive">
            {t(`gpuSetup.fallback.${known.includes(data.fallback) ? data.fallback : 'stopped'}`)}
          </p>
          {/* a crashed card stays unusable until the application restarts */}
          {data.fallback !== 'stopped' && (
            <Button size="sm" variant="outline" onClick={() => apply(testCard)}>
              {t('gpuSetup.retryCard')}
            </Button>
          )}
        </div>
      ) : data.changing ? (
        <p>{t(`gpuSetup.changing.${data.device}`)}</p>
      ) : (
        <p>{t(data.device === 'card' ? 'gpuSetup.active' : 'gpuSetup.cpuChosen', values)}</p>
      )}
      {!data.preference_locked && (
        <div className="flex items-center gap-2">
          <span id="gpu-choice">{t('gpuSetup.choice')}</span>
          <Select
            value={data.preference}
            onValueChange={(device_preference) =>
              apply(async () => {
                await apiClient.updateGenerationSettings({
                  device_preference: device_preference as GpuSetup['preference'],
                });
                // leaving « processor »: the card was not tested while it was set aside
                if (device_preference !== 'cpu') await testCard();
              })
            }
          >
            <SelectTrigger className="w-48" aria-labelledby="gpu-choice">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {CHOICES.map((choice) => (
                <SelectItem key={choice} value={choice}>
                  {t(`gpuSetup.choices.${choice}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
      {failed && (
        <p role="alert" className="text-destructive">
          {t('gpuSetup.choiceFailed')}
        </p>
      )}
    </>
  );
}

/** One real sentence with the person's own voice: the only honest answer to « how long on my PC ». */
function SpeedTest({ data }: { data: GpuSetup }) {
  const { t } = useTranslation();
  const serverUrl = useServerStore((state) => state.serverUrl);
  const client = useQueryClient();
  const chosen = useUIStore((state) => state.pickedModel?.size);
  const size = chosen === '1.7B' || chosen === '0.6B' ? chosen : data.recommended_size;
  const [testing, setTesting] = useState(false);
  const [message, setMessage] = useState('');

  const test = async () => {
    setTesting(true);
    setMessage('');
    const response = await fetch(`${serverUrl}/backend/speed-test?model_size=${size}`, { method: 'POST' }).catch(
      () => null,
    );
    const body = await response?.json().catch(() => null);
    if (response?.ok) {
      setMessage(
        t(`gpuSetup.speed.${body.device}`, { seconds: body.seconds, sound: body.sound_seconds, model: body.model_size }),
      );
    } else {
      const code = body?.detail?.code;
      setMessage(t(`gpuSetup.speed.${['busy', 'no_voice', 'no_model'].includes(code) ? code : 'failed'}`, { model: size }));
    }
    setTesting(false);
    client.invalidateQueries({ queryKey: ['gpu-setup'] });
  };

  return (
    <div className="space-y-2 border-t border-border/60 pt-2">
      <p>{t('gpuSetup.recommended', { model: data.recommended_size })}</p>
      <Button size="sm" variant="outline" disabled={testing} onClick={test}>
        {t(testing ? 'gpuSetup.speed.running' : 'gpuSetup.speed.test')}
      </Button>
      <p role="status">{message}</p>
    </div>
  );
}
