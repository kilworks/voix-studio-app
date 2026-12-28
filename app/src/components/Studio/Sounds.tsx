import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { Download, Pencil, Play, RefreshCw, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import { useToast } from '@/components/ui/use-toast';
import { apiClient } from '@/lib/api/client';
import type { HistoryResponse } from '@/lib/api/types';
import { useExportGenerationAudio, useHistory } from '@/lib/hooks/useHistory';
import { isRunning, useCancelSound, versionsOf } from '@/lib/hooks/useSound';
import { useTimbreName } from '@/lib/hooks/useTimbreName';
import { cn } from '@/lib/utils/cn';
import { formatAbsoluteDate } from '@/lib/utils/format';
import { useGenerationStore } from '@/stores/generationStore';
import { usePlayerStore } from '@/stores/playerStore';

/** The latest sounds, with what one does most. Everything else is on the full list. */
export function Sounds({ onOpen }: { onOpen: (sound: HistoryResponse) => void }) {
  const { t } = useTranslation();
  const { toast } = useToast();
  const { data } = useHistory({ limit: 30 });
  const client = useQueryClient();
  const addPending = useGenerationStore((s) => s.addPendingGeneration);
  const again = useMutation({
    mutationFn: (id: string) => apiClient.retryGeneration(id),
    onSuccess: (made) => addPending(made.id),
    onError: (e: Error) =>
      toast({ title: t('studio.result.failed'), description: e.message, variant: 'destructive' }),
    onSettled: () => client.invalidateQueries({ queryKey: ['history'] }),
  });
  const cancel = useCancelSound();
  const download = useExportGenerationAudio();
  const play = usePlayerStore((s) => s.setAudioWithAutoPlay);
  const playing = usePlayerStore((s) => (s.isPlaying ? s.audioId : null));
  const timbreName = useTimbreName();
  // One cancelled on purpose is not a sound, nor a failure to look at
  const sounds = (data?.items ?? []).filter((s) => s.error !== 'Generation cancelled');

  if (data && !sounds.length)
    return <p className="text-muted-foreground">{t('studio.sounds.none')}</p>;
  return (
    <>
      <ul className="min-h-0 flex-1 divide-y divide-border overflow-y-auto pr-2">
        {sounds.map((sound) => {
          const ready = sound.status === 'completed';
          const { heard } = versionsOf(sound);
          return (
            <li
              key={sound.id}
              className={cn(
                'flex gap-3 px-2 py-3',
                playing === sound.id && 'on-accent bg-sound text-sound-foreground [&_*]:text-inherit',
              )}
            >
              <Button
                size="icon"
                variant="outline"
                className={cn('shrink-0', playing === sound.id && 'border-sound-foreground')}
                disabled={!ready}
                aria-label={t('studio.examples.play', { text: sound.text })}
                onClick={() =>
                  play(
                    heard
                      ? apiClient.getVersionAudioUrl(heard.id)
                      : apiClient.getAudioUrl(sound.id),
                    sound.id,
                    sound.profile_id,
                    sound.text.slice(0, 50),
                  )
                }
              >
                <Play className="fill-current" />
              </Button>
              <div className="min-w-0 flex-1 space-y-1">
                <p className="line-clamp-2 break-words text-[15px] font-bold leading-snug">
                  {sound.text}
                </p>
                <p
                  className={cn(
                    'text-sm',
                    sound.status === 'failed' ? 'text-destructive' : 'text-muted-foreground',
                  )}
                >
                  {sound.profile_name},{' '}
                  {ready
                    ? t('studio.sounds.seconds', { seconds: (sound.duration ?? 0).toFixed(1) })
                    : t(isRunning(sound) ? 'studio.sounds.making' : 'studio.sounds.failed')}
                  {ready && `, ${timbreName(heard?.effects_chain)}`}
                  {`, ${formatAbsoluteDate(sound.created_at)}`}
                </p>
                {sound.status === 'failed' && (
                  <p className="break-words text-sm text-destructive">{sound.error}</p>
                )}
                <div className="flex gap-4">
                  {isRunning(sound) ? (
                    <Button size="sm" variant="outline" onClick={() => cancel.mutate(sound.id)}>
                      <X />
                      {t('common.cancel')}
                    </Button>
                  ) : (
                    <>
                      <Button
                        size="sm"
                        variant="link"
                        className="px-0 text-accent underline"
                        onClick={() => onOpen(sound)}
                      >
                        <Pencil />
                        {t('studio.sounds.open')}
                      </Button>
                      {!ready && (
                        <Button
                          size="sm"
                          variant="link"
                          className="px-0 text-accent underline"
                          disabled={again.isPending}
                          onClick={() => again.mutate(sound.id)}
                        >
                          <RefreshCw />
                          {t('studio.result.tryAgain')}
                        </Button>
                      )}
                      {ready && (
                        <Button
                          size="sm"
                          variant="link"
                          className="px-0 text-accent underline"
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
                      )}
                    </>
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>
      <Button variant="outline" asChild>
        <Link to="/sounds">{t('studio.sounds.all')}</Link>
      </Button>
    </>
  );
}
