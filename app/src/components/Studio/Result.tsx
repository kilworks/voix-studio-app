import { useQueryClient } from '@tanstack/react-query';
import { Download, Play, RefreshCw } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { Button } from '@/components/ui/button';
import { useToast } from '@/components/ui/use-toast';
import { apiClient } from '@/lib/api/client';
import type { EffectConfig } from '@/lib/api/types';
import { useExportGenerationAudio } from '@/lib/hooks/useHistory';
import { isRunning, useCancelSound, useSound, versionsOf } from '@/lib/hooks/useSound';
import { useTimbreName } from '@/lib/hooks/useTimbreName';
import { sameChain } from '@/lib/timbre';
import { cn } from '@/lib/utils/cn';
import { usePlayerStore } from '@/stores/playerStore';
import { useStudioStore } from '@/stores/studioStore';
import { useUIStore } from '@/stores/uiStore';
import { Waiting } from './Waiting';

/** The sound of the last Generate: waiting, failed, or ready to hear, redo and download. */
export function Result({ onAgain, blocked }: { onAgain: () => void; blocked: boolean }) {
  const { t } = useTranslation();
  const { toast } = useToast();
  const client = useQueryClient();
  const { takes, shown, show, startedAt, asked, text } = useStudioStore();
  const voiceChosen = useUIStore((s) => s.selectedProfileId);
  const { data: sound, error, refetch } = useSound(shown);
  const cancel = useCancelSound();
  const download = useExportGenerationAudio();
  const play = usePlayerStore((s) => s.setAudioWithAutoPlay);
  const { heard, clean } = versionsOf(sound);
  const timbreName = useTimbreName();
  // The timbre that could not be applied: tried again only when asked or when it changes
  const [refused, setRefused] = useState<EffectConfig[] | null>(null);
  const [applying, setApplying] = useState(false);

  const ready = sound?.status === 'completed';
  // Only a timbre the person has just chosen for this very voice: never the one of another selection
  const chain = asked && asked.profileId === sound?.profile_id ? asked.chain : null;
  const outdated = ready && !!heard && !!chain && !sameChain(heard.effects_chain, chain);

  // The sound follows the sliders, in a new version. One request at a time: the last position wins.
  useEffect(() => {
    if (!sound || !chain || !outdated || applying || refused === chain) return;
    setApplying(true);
    apiClient
      .setTimbre(sound.id, chain)
      .then(async (version) => {
        play(
          apiClient.getVersionAudioUrl(version.id),
          sound.id,
          sound.profile_id,
          sound.text.slice(0, 50),
        );
        await client.invalidateQueries({ queryKey: ['history'] });
      })
      .catch(() => setRefused(chain))
      .finally(() => setApplying(false));
  }, [sound, outdated, applying, refused, chain, client, play]);

  if (!shown) return <p className="text-muted-foreground">{t('studio.result.none')}</p>;
  if (error)
    return (
      <Problem text={t('studio.result.lost')}>
        <Button variant="outline" onClick={() => refetch()}>
          {t('studio.result.tryAgain')}
        </Button>
      </Problem>
    );
  if (!sound || isRunning(sound))
    return (
      <>
        <Takes takes={takes} shown={shown} show={show} />
        <Waiting
          sound={sound}
          startedAt={startedAt}
          cancelling={takes.includes(cancel.variables ?? '') && !cancel.isError}
          // every take of this press: cancelling one of three would look like nothing happened
          onCancel={() => takes.forEach((id) => cancel.mutate(id))}
        />
      </>
    );
  const again = (
    <Button variant="outline" onClick={onAgain} disabled={blocked}>
      <RefreshCw />
      {t('studio.result.tryAgain')}
    </Button>
  );
  // Stopped by the person: said, but it is no error
  if (sound.error === 'Generation cancelled')
    return (
      <div role="status" className="flex items-center justify-between gap-3">
        {t('studio.result.cancelled')}
        {again}
      </div>
    );
  if (sound.status === 'failed')
    return (
      <Problem text={t('studio.result.failed')} detail={sound.error}>
        {again}
      </Problem>
    );

  const listen = (id: string | undefined) =>
    play(
      id ? apiClient.getVersionAudioUrl(id) : apiClient.getAudioUrl(sound.id),
      sound.id,
      sound.profile_id,
      sound.text.slice(0, 50),
    );
  const changed = !!clean && clean.id !== heard?.id;
  return (
    <div className="space-y-2">
      <Takes takes={takes} shown={shown} show={show} />
      <p className="break-words">
        <span className="font-display text-base text-white">{sound.profile_name}</span>
        {`, ${timbreName(heard?.effects_chain)}`}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={() => listen(heard?.id)} disabled={applying}>
          <Play className="fill-current" />
          {t(changed ? 'studio.result.withTimbre' : 'studio.result.play')}
        </Button>
        {changed && (
          <Button variant="outline" onClick={() => listen(clean?.id)}>
            <Play className="fill-current" />
            {t('studio.result.original')}
          </Button>
        )}
        {/* it speaks the line above in the voice chosen: another take of this sound only if both are its own */}
        {sound.profile_id === voiceChosen && sound.text === text.trim() && (
          <Button variant="outline" onClick={onAgain} disabled={blocked}>
            <RefreshCw />
            {t('studio.result.redo')}
          </Button>
        )}
        <Button
          variant="outline"
          disabled={applying || download.isPending}
          onClick={() =>
            download.mutate(
              { generationId: sound.id, text: sound.text },
              {
                onError: (e) =>
                  toast({
                    title: t('studio.result.notSaved'),
                    description: e.message,
                    variant: 'destructive',
                  }),
              },
            )
          }
        >
          <Download />
          {t('studio.result.download')}
        </Button>
      </div>
      <p
        role="status"
        className="rounded-r-md border-l-[3px] border-accent bg-background px-3 py-2 text-[13px] font-semibold"
      >
        {applying
          ? t('studio.result.applying')
          : t('studio.result.about', { seconds: (sound.duration ?? 0).toFixed(1) })}
      </p>
      {outdated && refused === chain && (
        <Problem text={t('studio.result.timbreFailed')}>
          <Button variant="outline" onClick={() => setRefused(null)}>
            {t('studio.result.tryAgain')}
          </Button>
        </Problem>
      )}
    </div>
  );
}

function Takes({
  takes,
  shown,
  show,
}: {
  takes: string[];
  shown: string;
  show: (id: string) => void;
}) {
  const { t } = useTranslation();
  if (takes.length < 2) return null;
  return (
    <div role="group" aria-label={t('studio.takes.label')} className="flex gap-2">
      {takes.map((id, index) => (
        <button
          key={id}
          type="button"
          aria-pressed={id === shown}
          onClick={() => show(id)}
          className={cn(
            'h-8 rounded-md border px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 ring-offset-card',
            id === shown
              ? 'border-accent bg-accent text-accent-foreground'
              : 'border-input hover:border-accent',
          )}
        >
          {t('studio.takes.one', { number: index + 1 })}
        </button>
      ))}
    </div>
  );
}

/** What happened, and the button that gets out of it. */
export function Problem({
  text,
  detail,
  children,
}: {
  text: string;
  detail?: string;
  children?: React.ReactNode;
}) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-3 rounded-md border-2 border-l-[6px] border-destructive bg-card p-3 text-destructive"
    >
      <div className="min-w-0 flex-1">
        <p className="font-bold">{text}</p>
        {detail && <p className="break-words text-sm text-foreground">{detail}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-foreground">
        {children}
        <DebugButton error={detail || text} />
      </div>
    </div>
  );
}
