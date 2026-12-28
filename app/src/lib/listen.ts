import { apiClient } from '@/lib/api/client';
import type { EffectConfig, HistoryResponse } from '@/lib/api/types';
import { versionsOf } from '@/lib/hooks/useSound';
import { sameChain } from '@/lib/timbre';
import { usePlayerStore } from '@/stores/playerStore';

/** The version of a sound that already has this effect, if there is one. */
export function versionWith(sound: HistoryResponse, chain: EffectConfig[]) {
  const { heard, clean } = versionsOf(sound);
  if (sameChain(heard?.effects_chain, chain)) return heard;
  return sound.versions?.find(
    (v) =>
      (v.id === clean?.id || v.source_version_id === clean?.id) &&
      sameChain(v.effects_chain, chain),
  );
}

let preview = '';

/** Plays a finished sound with an effect. Listening never writes: what is not made yet is a preview, not kept. */
export async function listen(sound: HistoryResponse, chain: EffectConfig[]) {
  const made = versionWith(sound, chain);
  let url = made ? apiClient.getVersionAudioUrl(made.id) : apiClient.getAudioUrl(sound.id);
  if (!made && (sound.versions?.length || chain.length)) {
    URL.revokeObjectURL(preview);
    preview = URL.createObjectURL(await apiClient.previewEffects(sound.id, chain));
    url = preview;
  }
  usePlayerStore
    .getState()
    .setAudioWithAutoPlay(url, sound.id, sound.profile_id, sound.text.slice(0, 50));
}
