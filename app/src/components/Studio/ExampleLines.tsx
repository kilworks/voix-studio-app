import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Play, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import { apiClient } from '@/lib/api/client';
import type { EffectConfig, GenerationRequest, VoiceProfileResponse } from '@/lib/api/types';
import LINES from '@/lib/exampleLines.json';
import { isRunning, useCancelSound, useSound } from '@/lib/hooks/useSound';
import { useModelFor } from '@/lib/hooks/useSpeechModel';
import { listen } from '@/lib/listen';
import { TONES, type Tone } from '@/lib/tones';
import { cn } from '@/lib/utils/cn';
import { useGenerationStore } from '@/stores/generationStore';
import { usePlayerStore } from '@/stores/playerStore';
import { useStudioStore } from '@/stores/studioStore';

export type Tones = Partial<Record<Tone, VoiceProfileResponse>>;
type Line = (typeof LINES)[number];
type Player = ReturnType<typeof useExamplePlayer>;
interface Hearing {
  profile: VoiceProfileResponse;
  line: Line;
  chain: EffectConfig[];
}
const GENRES = [...new Set(LINES.map((line) => line.genre))];

/** What a voice says when it is listened to in the list of voices. */
export const HELLO = LINES.find((line) => line.tone === 'neutral') ?? LINES[0];

/** Says an example line in a voice with a timbre: made the first time, kept, then played at once. */
export function useExamplePlayer() {
  const modelFor = useModelFor();
  const client = useQueryClient();
  const setExample = useStudioStore((s) => s.setExample);
  const addPending = useGenerationStore((s) => s.addPendingGeneration);
  return useMutation({
    mutationFn: async ({ profile, line, chain }: Hearing) => {
      const kept = (
        await apiClient.listHistory({ profile_id: profile.id, search: line.text, limit: 100 })
      ).items.find((s) => s.text === line.text && s.status === 'completed');
      if (kept) return listen(kept, chain);
      // chosen or only listened to, a voice speaks with the model of the same rule
      const { engine, size } = modelFor(profile);
      const made = await apiClient.generateSpeech({
        engine,
        model_size: size,
        profile_id: profile.id,
        text: line.text,
        language: 'en',
        effects_chain: chain,
        require_downloaded: true,
      } as GenerationRequest);
      setExample(`${profile.id}:${line.id}`, made.id);
      addPending(made.id); // plays by itself when it is ready
    },
    onSettled: () => client.invalidateQueries({ queryKey: ['history'] }),
  });
}

/** How far an example is: being made (and stoppable), or why it was not. */
export function useExample(player: Player, profile: VoiceProfileResponse | undefined, line: Line) {
  const key = `${profile?.id}:${line.id}`;
  const making = useStudioStore((s) => s.examples[key]);
  const setExample = useStudioStore((s) => s.setExample);
  const { data: sound } = useSound(making?.id);
  const asked =
    player.variables?.line.id === line.id && player.variables.profile.id === profile?.id;
  useEffect(() => {
    if (sound?.status === 'completed' || sound?.error === 'Generation cancelled')
      setExample(key, null);
  }, [sound, key, setExample]);
  return {
    making: making?.id,
    forget: () => setExample(key, null),
    waiting: (!!making && (!sound || isRunning(sound))) || (player.isPending && asked),
    failed:
      asked && player.isError
        ? player.error.message
        : sound?.status === 'failed' && sound.error !== 'Generation cancelled'
          ? (sound.error ?? '')
          : null,
  };
}

export function ExampleState({ state }: { state: ReturnType<typeof useExample> }) {
  const { t } = useTranslation();
  const cancel = useCancelSound();
  return (
    <>
      {state.waiting && (
        <p role="status" className="flex flex-wrap items-center justify-between gap-2 text-sm">
          {t('studio.examples.making')}
          {state.making && (
            <Button
              size="sm"
              variant="outline"
              disabled={cancel.isPending}
              onClick={() => cancel.mutate(state.making ?? '')}
            >
              <X />
              {t('common.cancel')}
            </Button>
          )}
        </p>
      )}
      {state.failed !== null && (
        <p role="alert" className="break-words text-sm text-destructive">
          {t('studio.examples.failed')} {state.failed}
        </p>
      )}
    </>
  );
}

export function ExampleLines({
  tones,
  player,
  chain,
  blocked,
  voice,
  onUse,
}: {
  tones: Tones;
  player: Player;
  /** The timbre chosen now, or null for the one kept with each tone */
  chain: EffectConfig[] | null;
  blocked: boolean;
  voice: string;
  onUse: (text: string, tone: Tone) => void;
}) {
  const { t } = useTranslation();
  const [genre, setGenre] = useState('');
  const [tone, setTone] = useState('');
  const absent = voice ? TONES.filter((name) => !tones[name]) : [];
  const lines = LINES.filter((l) => (!genre || l.genre === genre) && (!tone || l.tone === tone));
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex flex-wrap gap-2">
        <Filter
          label={t('studio.examples.genre')}
          value={genre}
          onChange={setGenre}
          choices={GENRES}
          prefix="studio.examples.genres"
        />
        <Filter
          label={t('studio.examples.tone')}
          value={tone}
          onChange={setTone}
          choices={[...TONES]}
          prefix="gameLines.tones"
        />
      </div>
      {!!absent.length && (
        <p className="text-sm text-muted-foreground">
          {t('studio.examples.instead', {
            voice,
            tones: absent.map((name) => t(`gameLines.tones.${name}`)).join(t('studio.tone.and')),
          })}
        </p>
      )}
      <ul className="min-h-0 flex-1 divide-y divide-border overflow-y-auto pr-2">
        {lines.map((line) => (
          <ExampleLine
            key={line.id}
            line={line}
            tones={tones}
            player={player}
            chain={chain}
            blocked={blocked}
            onUse={onUse}
          />
        ))}
        {!lines.length && (
          <li className="py-3 text-muted-foreground">{t('studio.examples.none')}</li>
        )}
      </ul>
    </div>
  );
}

function Filter(props: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  choices: string[];
  prefix: string;
}) {
  const { t } = useTranslation();
  return (
    <select
      aria-label={props.label}
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
      className="h-10 min-w-0 flex-1 rounded-md border border-input bg-card px-2 text-sm font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <option value="">{props.label}</option>
      {props.choices.map((choice) => (
        <option key={choice} value={choice}>
          {t(`${props.prefix}.${choice}`)}
        </option>
      ))}
    </select>
  );
}

function ExampleLine({
  line,
  tones,
  player,
  chain,
  blocked,
  onUse,
}: {
  line: Line;
  tones: Tones;
  player: Player;
  chain: EffectConfig[] | null;
  blocked: boolean;
  onUse: (text: string, tone: Tone) => void;
}) {
  const { t } = useTranslation();
  const asked = line.tone as Tone;
  const profile = tones[asked] ?? tones.neutral ?? Object.values(tones)[0];
  const state = useExample(player, profile, line);
  const playing = usePlayerStore((s) => s.isPlaying && s.title === line.text.slice(0, 50));

  return (
    <li
      className={cn(
        'flex gap-3 px-2 py-3',
        playing && 'on-accent bg-sound text-sound-foreground [&_*]:text-inherit',
      )}
    >
      <Button
        size="icon"
        variant="outline"
        className={cn('shrink-0', playing && 'border-sound-foreground')}
        disabled={blocked || !profile || state.waiting}
        aria-label={t('studio.examples.play', { text: line.text })}
        onClick={() => {
          state.forget();
          if (profile)
            player.mutate({ profile, line, chain: chain ?? profile.effects_chain ?? [] });
        }}
      >
        <Play className="fill-current" />
      </Button>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-[15px] font-bold leading-snug">{line.text}</p>
        <div className="flex flex-wrap items-center justify-between gap-x-3 text-sm text-muted-foreground">
          <span>
            {t(`studio.examples.genres.${line.genre}`)}, {t(`gameLines.tones.${asked}`)}
          </span>
          <Button
            size="sm"
            variant="link"
            className="px-0 text-accent underline"
            onClick={() => onUse(line.text, asked)}
          >
            {t('studio.examples.use')}
          </Button>
        </div>
        <ExampleState state={state} />
      </div>
    </li>
  );
}
