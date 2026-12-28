import { Loader2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { Button } from '@/components/ui/button';
import type { VoiceProfileResponse } from '@/lib/api/types';
import { useProfiles, useStarterVoices } from '@/lib/hooks/useProfiles';
import { groupVoices } from '@/lib/tones';
import { cn } from '@/lib/utils/cn';

/** The voices delivered with the application. Pressing a name chooses it and goes on. */
export function VoiceStep({
  chosen,
  onChoose,
  onReadyMade,
}: {
  chosen: VoiceProfileResponse | null;
  onChoose: (voice: VoiceProfileResponse) => void;
  onReadyMade: () => void;
}) {
  const { t } = useTranslation();
  const { data: state } = useStarterVoices();
  const { data: profiles, isLoading } = useProfiles();
  const voices = groupVoices((profiles ?? []).filter((profile) => profile.included))
    .map(({ name, tones }) => ({ name, profile: tones.neutral ?? Object.values(tones)[0] }))
    .filter((voice): voice is { name: string; profile: VoiceProfileResponse } => !!voice.profile)
    .sort((a, b) => a.name.localeCompare(b.name));

  return (
    <div className="space-y-4">
      <ul className="grid grid-cols-2 gap-3 empty:hidden">
        {voices.map(({ name, profile }) => (
          <li key={profile.id}>
            <button
              type="button"
              aria-pressed={chosen?.id === profile.id}
              onClick={() => onChoose(profile)}
              className={cn(
                'w-full break-words rounded-md border px-4 py-4 text-left font-display focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                chosen?.id === profile.id
                  ? 'on-accent border-accent bg-accent text-accent-foreground'
                  : 'border-border hover:bg-popover',
              )}
            >
              {name}
            </button>
          </li>
        ))}
      </ul>
      {(isLoading || state === 'loading') && (
        <p role="status" className="flex items-center gap-2 text-sm">
          <Loader2 className="h-4 w-4 animate-spin" />
          {t('setup.voice.loading')}
        </p>
      )}
      {!isLoading && state !== 'loading' && !voices.length && (
        <div role="alert" className="flex flex-wrap items-center gap-3 text-sm">
          <p className="w-full">{t('setup.voice.none')}</p>
          <Button onClick={onReadyMade}>{t('setup.voice.readyMade')}</Button>
          <DebugButton error={t('setup.voice.none')} />
        </div>
      )}
    </div>
  );
}
