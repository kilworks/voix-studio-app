import { MoreHorizontal, Play, Plus, Upload } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useToast } from '@/components/ui/use-toast';
import type { VoiceProfileResponse } from '@/lib/api/types';
import { useDeleteProfile, useExportProfile, useStarterVoices } from '@/lib/hooks/useProfiles';
import type { Tone } from '@/lib/tones';
import { cn } from '@/lib/utils/cn';
import { useUIStore } from '@/stores/uiStore';
import { ExampleState, HELLO, type Tones, useExample, type useExamplePlayer } from './ExampleLines';

export interface Voice {
  name: string;
  tones: Tones;
}

/** The voices, one row each. The one chosen is green, so the eye goes from the name to the text. */
export function Voices({
  voices,
  loading,
  selectedId,
  onSelect,
  player,
  listenBlocked,
  onImport,
}: {
  voices: Voice[];
  loading: boolean;
  selectedId: string | null;
  onSelect: (profileId: string) => void;
  player: ReturnType<typeof useExamplePlayer>;
  listenBlocked: boolean;
  onImport: () => void;
}) {
  const { t } = useTranslation();
  const { toast } = useToast();
  const openForm = useUIStore((s) => s.setProfileDialogOpen);
  const edit = useUIStore((s) => s.setEditingProfileId);
  const exportVoice = useExportProfile();
  const remove = useDeleteProfile();
  const { data: starter } = useStarterVoices();
  const [removing, setRemoving] = useState<VoiceProfileResponse | null>(null);
  const failed = (error: Error) => toast({ title: error.message, variant: 'destructive' });

  return (
    <section aria-labelledby="voices-title" className="flex min-h-0 flex-col gap-3">
      <h2 id="voices-title" className="text-xs font-extrabold uppercase tracking-widest text-accent">
        {t('studio.voices.title')}
      </h2>
      <ul className="min-h-0 divide-y overflow-y-auto rounded-lg border bg-card empty:hidden">
        {voices.map((voice) => {
          const chosen = Object.values(voice.tones).find((p) => p.id === selectedId);
          const profile = chosen ?? voice.tones.neutral ?? Object.values(voice.tones)[0];
          return (
            <li
              key={voice.name}
              className={cn(
                'flex flex-wrap items-center',
                chosen ? 'on-accent bg-accent text-accent-foreground' : 'hover:bg-popover',
              )}
            >
              <button
                type="button"
                aria-pressed={!!chosen}
                onClick={() => !chosen && onSelect(profile.id)}
                className="min-w-0 flex-1 rounded-md px-3 py-2 text-left focus-visible:outline-none focus-visible:ring-inset focus-visible:ring-2 focus-visible:ring-ring"
              >
                <span className="block break-words font-display text-sm leading-tight">
                  {voice.name}
                </span>
                <span
                  className={cn(
                    'block text-xs',
                    chosen ? 'text-accent-foreground' : 'text-muted-foreground',
                  )}
                >
                  {(Object.keys(voice.tones) as Tone[])
                    .map((tone) => t(`gameLines.tones.${tone}`))
                    .join(', ')}
                </span>
                {profile.included && (
                  <span
                    className={cn(
                      'block text-xs',
                      chosen ? 'text-accent-foreground' : 'text-muted-foreground',
                    )}
                  >
                    {t('studio.voices.included')}
                    {chosen && <span className="block">{t('studio.voices.agreement')}</span>}
                  </span>
                )}
              </button>
              <Button
                size="icon"
                variant="ghost"
                className="h-9 w-8 shrink-0"
                disabled={listenBlocked}
                aria-label={t('studio.voices.listen', { name: voice.name })}
                title={t('studio.voices.listen', { name: voice.name })}
                onClick={() => {
                  // in its own timbre, whatever is being tried on the voice chosen
                  const chain = profile.effects_chain ?? [];
                  player.mutate({ profile, line: HELLO, chain });
                }}
              >
                <Play className="fill-current" />
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="h-9 w-8 shrink-0"
                    aria-label={t('studio.voices.more', { name: voice.name })}
                  >
                    <MoreHorizontal />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start">
                  {/* the three act on one recording: say which when the voice has several */}
                  {Object.keys(voice.tones).length > 1 && (
                    <DropdownMenuLabel>{profile.name}</DropdownMenuLabel>
                  )}
                  <DropdownMenuItem
                    onClick={() => {
                      edit(profile.id);
                      openForm(true);
                    }}
                  >
                    {t('studio.voices.edit')}
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onClick={() => exportVoice.mutate(profile.id, { onError: failed })}
                  >
                    {t('studio.voices.save')}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setRemoving(profile)}>
                    {t('studio.voices.delete')}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <Hearing player={player} profile={profile} />
            </li>
          );
        })}
      </ul>
      {starter === 'loading' && (
        <output className="text-muted-foreground">{t('studio.voices.starterLoading')}</output>
      )}
      {starter === 'failed' && <p role="alert">{t('studio.voices.starterFailed')}</p>}
      {!voices.length && !loading && starter !== 'loading' && (
        <p className="text-muted-foreground">{t('studio.voices.none')}</p>
      )}
      <div className="flex flex-col gap-2">
        <Button variant={voices.length ? 'outline' : 'default'} onClick={() => openForm(true)}>
          <Plus />
          {t('studio.voices.add')}
        </Button>
        <Button variant="outline" onClick={onImport}>
          <Upload />
          {t('studio.voices.import')}
        </Button>
      </div>

      <Dialog open={!!removing} onOpenChange={(open) => !open && setRemoving(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('profiles.deleteDialog.title')}</DialogTitle>
            <DialogDescription>
              {t('profiles.deleteDialog.body', { name: removing?.name })}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setRemoving(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              variant="destructive"
              disabled={remove.isPending}
              onClick={() =>
                removing &&
                remove.mutate(removing.id, { onError: failed, onSettled: () => setRemoving(null) })
              }
            >
              {t('common.delete')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}

/** What became of listening to this voice, whatever list is open on the right. */
function Hearing({
  player,
  profile,
}: {
  player: ReturnType<typeof useExamplePlayer>;
  profile: VoiceProfileResponse;
}) {
  const state = useExample(player, profile, HELLO);
  if (!state.waiting && state.failed === null) return null;
  return (
    <div className="basis-full px-3 pb-2">
      <ExampleState state={state} />
    </div>
  );
}
