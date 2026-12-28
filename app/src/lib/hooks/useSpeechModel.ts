import { useQuery } from '@tanstack/react-query';
import { apiClient } from '@/lib/api/client';
import type { VoiceProfileResponse } from '@/lib/api/types';
import { useGpuSetup } from '@/lib/hooks/useGpuSetup';
import { useSmallGpuVramMb } from '@/lib/hooks/useGpuVram';
import { useProfiles } from '@/lib/hooks/useProfiles';
import { chooseLineModel, chooseModel, type Known, type SpeechModel } from '@/lib/voiceModel';
import { useUIStore } from '@/stores/uiStore';

/** The rule of lib/voiceModel.ts with what the screen knows now. */
export function useModelFor(choose: (known: Known) => SpeechModel = chooseModel) {
  const { data: status } = useQuery({
    queryKey: ['modelStatus'],
    queryFn: () => apiClient.getModelStatus(),
  });
  const advised = useGpuSetup().data?.recommended_size;
  const small = useSmallGpuVramMb() !== null;
  const picked = useUIStore((s) => s.pickedModel);
  return (voice?: VoiceProfileResponse | null, more?: Partial<Known>) =>
    choose({
      voiceId: voice?.id,
      voice,
      picked,
      card: advised,
      small,
      models: status?.models,
      ...more,
    });
}

/** The same for a voice of the game lines, with the model picked on that page. */
export function useLineModelFor() {
  const picked = useUIStore((s) => s.linesModel);
  return useModelFor((known) => chooseLineModel(known, picked));
}

/** The model the next Generate uses, for the voice chosen: what is shown is what is sent. */
export function useSpeechModel() {
  const voiceId = useUIStore((s) => s.selectedProfileId);
  const voice = useProfiles().data?.find((p) => p.id === voiceId);
  return useModelFor()(voice, { voiceId });
}
