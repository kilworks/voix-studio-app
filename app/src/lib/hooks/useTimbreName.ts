import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { apiClient } from '@/lib/api/client';
import type { EffectConfig } from '@/lib/api/types';
import { PRESET_NAMES, sameChain } from '@/lib/timbre';

/** The timbres offered as buttons. Natural is the empty chain. */
export function useTimbrePresets() {
  const { data } = useQuery({
    queryKey: ['effectPresets'],
    queryFn: () => apiClient.listEffectPresets(),
  });
  return [
    { name: 'Natural', effects_chain: [] as EffectConfig[] },
    ...PRESET_NAMES.flatMap((name) => data?.find((p) => p.name === name && p.is_builtin) ?? []),
  ];
}

/** The name of the timbre a sound carries: the one of its button, or « own settings ». */
export function useTimbreName() {
  const { t } = useTranslation();
  const presets = useTimbrePresets();
  return (chain: EffectConfig[] | null | undefined) =>
    t(
      `studio.timbre.preset.${presets.find((p) => sameChain(p.effects_chain, chain))?.name ?? 'own'}`,
    );
}
