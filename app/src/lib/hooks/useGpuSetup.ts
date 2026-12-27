import { useQuery } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useServerStore } from '@/stores/serverStore';
import { useUIStore } from '@/stores/uiStore';

export interface GpuSetup {
  nvidia: { name: string; vram_mb: number } | null;
  installed: boolean;
  outdated: boolean;
  unsupported: boolean;
  too_small: boolean;
  active: boolean;
  pack: string | null;
  pack_pieces: number;
  pack_problem: { code: string; part: string } | null;
  recommended_size: '1.7B' | '0.6B';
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
  });
}

/** Until the person picks a model, use the one that fits the card. */
export function useRecommendedModel() {
  const size = useGpuSetup().data?.recommended_size;
  const chosen = useUIStore((state) => state.selectedModelSize);
  const setSize = useUIStore((state) => state.setSelectedModelSize);
  const setSpeechModel = useUIStore((state) => state.setSelectedSpeechModel);
  useEffect(() => {
    if (size && !chosen) {
      setSize(size);
      setSpeechModel(`qwen-tts-${size}`);
    }
  }, [size, chosen, setSize, setSpeechModel]);
}
