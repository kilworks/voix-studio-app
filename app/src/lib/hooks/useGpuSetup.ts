import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { create } from 'zustand';
import { useToast } from '@/components/ui/use-toast';
import { apiClient } from '@/lib/api/client';
import { usePlatform } from '@/platform/PlatformContext';
import { useServerStore } from '@/stores/serverStore';

/** The official PyTorch for this card, fetched from pytorch.org when the person asks (services/engine_download.py). */
export interface GpuEngine {
  stage: 'download' | 'check' | 'unpack' | 'try' | 'ready' | 'failed' | null;
  /** Bytes received, and received by an earlier try that was cut. */
  done: number;
  partial: number;
  size: number;
  unpacked: number;
  error: string | null;
  /** What is missing on the disk, when that is the error. */
  gigabytes: number | null;
  installed: boolean;
  /** It did not start: set aside, the processor is used. */
  stopped: boolean;
  /** No sentence is being made: the server can restart. */
  idle: boolean;
}

export interface GpuSetup {
  engine: GpuEngine | null;
  /** This build comes with its own engine files (team builds). */
  has_pack: boolean;
  nvidia: { name: string; vram_mb: number } | null;
  installed: boolean;
  outdated: boolean;
  /** The graphics engine works on this card (backend/hardware_rules.json). */
  card_usable: boolean;
  /** AMD or Intel graphics found when there is no NVIDIA card. */
  other_card: string | null;
  note_en: string;
  /** The startup test of the card is still running. */
  checking: boolean;
  /** What computes the voices now: where the loaded model is, else where the next one goes. */
  device: 'card' | 'cpu';
  /** The sentence in progress ends on `device`, the next one uses the other. */
  changing: boolean;
  preference: 'auto' | 'cuda' | 'cpu';
  /** Set by an environment variable: the choice on screen would change nothing. */
  preference_locked: boolean;
  /** Why the card is set aside until the next test, or null. */
  fallback: string | null;
  active: boolean;
  pack: string | null;
  pack_pieces: number;
  pack_problem: { code: string; part: string } | null;
  recommended_size: '1.7B' | '0.6B';
  /** Memory of this PC when the 1.7B model can fill it: warn before loading it. */
  large_model_ram_gb: number | null;
  seconds_with_card: string;
  seconds_without: string;
}

export function useGpuSetup() {
  const serverUrl = useServerStore((state) => state.serverUrl);
  return useQuery({
    queryKey: ['gpu-setup', serverUrl],
    queryFn: async () => {
      const response = await fetch(`${serverUrl}/backend/gpu-setup`);
      if (!response.ok) throw new Error(response.statusText);
      return (await response.json()) as GpuSetup;
    },
    refetchInterval: ({ state: { data } }) =>
      data?.checking || data?.changing || ['download', 'check', 'unpack', 'try', 'ready'].includes(data?.engine?.stage ?? '') ? 1000 : 30_000,
  });
}

/** One restart at a time, whoever asks: the setup, the graphics card page, or the end of a download. */
const useRestart = create<{ status: 'idle' | 'restarting' | 'restart' }>(() => ({ status: 'idle' }));

/**
 * Starts the server again on the card: by hand with `restart`, and by itself once the engine was just downloaded
 * and tried, as soon as no sentence and no download is lost. `hold`: the screen is in the middle of something.
 */
export function useCardRestart(hold = false) {
  const { data } = useGpuSetup();
  const platform = usePlatform();
  const client = useQueryClient();
  const { status } = useRestart();

  const restart = async () => {
    if (useRestart.getState().status === 'restarting') return;
    useRestart.setState({ status: 'restarting' });
    let next: 'idle' | 'restart' = 'idle';
    try {
      // « use my card » after « Processor » was chosen: the last request wins
      if (data?.preference === 'cpu' && !data.preference_locked)
        await apiClient.updateGenerationSettings({ device_preference: 'auto' });
      await platform.lifecycle.setBackendOverride(null);
      await platform.lifecycle.restartServer();
    } catch {
      next = 'restart';
    }
    await client.invalidateQueries();
    useRestart.setState({ status: next });
  };

  const justInstalled = !!data?.installed && !data.active && data.engine?.stage === 'ready';
  const now =
    justInstalled && !!data?.engine?.idle && platform.metadata.isTauri && !hold && status === 'idle';
  // biome-ignore lint/correctness/useExhaustiveDependencies: once per installation
  useEffect(() => {
    if (now) void restart();
  }, [now]);

  return { status, restart, justInstalled };
}

/** Says once, on any screen, that the card gave up and that the processor went on with the same text. */
export function useCardFallbackNotice() {
  const { t } = useTranslation();
  const { toast } = useToast();
  const fallback = useGpuSetup().data?.fallback;
  useEffect(() => {
    if (fallback === 'out_of_memory' || fallback === 'stopped') {
      toast({ title: t('gpuSetup.fallbackTitle'), description: t(`gpuSetup.fallback.${fallback}`) });
    }
  }, [fallback, t, toast]);
}
