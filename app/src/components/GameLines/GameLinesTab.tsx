import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Play, Plus, RefreshCw } from 'lucide-react';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { ModelInstead } from '@/components/Generation/EngineModelSelector';
import { LargeModelNote } from '@/components/Generation/LargeModelNote';
import { Problem } from '@/components/Studio/Result';
import { TimbrePanel } from '@/components/Studio/TimbrePanel';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import { useToast } from '@/components/ui/use-toast';
import { isAdded } from '@/lib/addedModels';
import { apiClient } from '@/lib/api/client';
import type { EffectConfig, HistoryResponse } from '@/lib/api/types';
import { modelLabel, ttsModelName } from '@/lib/constants/engines';
import EXAMPLES from '@/lib/exampleLines.json';
import { useProfiles } from '@/lib/hooks/useProfiles';
import { useLineModelFor } from '@/lib/hooks/useSpeechModel';
import { listen } from '@/lib/listen';
import { sameChain } from '@/lib/timbre';
import { TONES } from '@/lib/tones';
import { cn } from '@/lib/utils/cn';
import type { LinesModel, SpeechModel } from '@/lib/voiceModel';
import { usePlayerStore } from '@/stores/playerStore';
import { usePlatform } from '@/platform/PlatformContext';
import { useServerStore } from '@/stores/serverStore';
import { useUIStore } from '@/stores/uiStore';
import { useServerHealth } from '@/lib/hooks/useServer';

const FIELD =
  'h-10 rounded-md border border-input bg-card px-2 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';

interface Line {
  id: string;
  character: string;
  text: string;
  tone: string;
  version: number;
  state: 'todo' | 'queued' | 'ok' | 'failed' | 'stale' | 'blocked';
  problem: string;
  chosen: string;
  takes: { id: string; duration: number; timbre: EffectConfig[] | null }[];
  running: string[];
  error: string;
}
interface Project {
  lines: Line[];
  characters: { name: string; voice: string }[];
}
interface Voice {
  name: string;
  tones: Record<string, string>;
}

function Likeness({ base, take }: { base: string; take: string }) {
  const { t } = useTranslation();
  const result = useQuery({
    queryKey: ['likeness', take],
    queryFn: async () => {
      const response = await fetch(`${base}/game/likeness/${take}`);
      return response.ok ? ((await response.json()) as { score: number; level: string }) : null;
    },
    staleTime: Number.POSITIVE_INFINITY,
  });
  if (!result.data) return null;
  return (
    <span className={result.data.level === 'far' ? 'text-destructive' : undefined}>
      , {t(`gameLines.likeness.${result.data.level}`)}
    </span>
  );
}

export function GameLinesTab() {
  const { t } = useTranslation();
  const { toast } = useToast();
  const client = useQueryClient();
  const platform = usePlatform();
  const { data: health } = useServerHealth();
  const base = useServerStore((s) => s.serverUrl);
  const fileInput = useRef<HTMLInputElement>(null);
  const play = usePlayerStore((s) => s.setAudioWithAutoPlay);
  const playing = usePlayerStore((s) => (s.isPlaying ? s.audioId : null));
  const { data: profiles } = useProfiles();
  const [timbreOf, setTimbreOf] = useState<string | null>(null);
  const [naming, setNaming] = useState(false);
  const [following, setFollowing] = useState<{ done: number; count: number } | null>(null);
  const stopFollowing = useRef(false);
  const [draft, setDraft] = useState({ id: '', character: '', text: '' });
  const [name, setName] = useState(() => localStorage.getItem('voicebox:game-project') ?? '');
  const [newName, setNewName] = useState('');
  const [takes, setTakes] = useState(1);
  const picked = useUIStore((s) => s.linesModel);
  const pickModel = useUIStore((s) => s.pickLinesModel);
  const modelFor = useLineModelFor();
  const { data: models } = useQuery({
    queryKey: ['modelStatus'],
    queryFn: () => apiClient.getModelStatus(),
  });
  const [resample, setResample] = useState(false);
  const [failedOnly, setFailedOnly] = useState(false);

  async function api<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(`${base}/game${path}`, init);
    if (!response.ok) {
      const detail = (await response.json().catch(() => null))?.detail;
      throw Object.assign(new Error(typeof detail === 'string' ? detail : response.statusText), {
        status: response.status,
      });
    }
    return response.json();
  }
  const send = (method: string, body: unknown): RequestInit => ({
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const path = `/projects/${encodeURIComponent(name)}`;

  const projects = useQuery({
    queryKey: ['game', 'projects'],
    queryFn: () => api<string[]>('/projects'),
  });
  const voices = useQuery({ queryKey: ['game', 'voices'], queryFn: () => api<Voice[]>('/voices') });
  const project = useQuery({
    queryKey: ['game', 'project', name],
    queryFn: () => api<Project>(path),
    enabled: !!name,
    refetchInterval: (query) =>
      query.state.data?.lines.some((l) => l.state === 'queued') ? 1000 : false,
  });

  const run = useMutation({
    mutationFn: (work: () => Promise<unknown>) => work(),
    onSettled: () => client.invalidateQueries({ queryKey: ['game'] }),
  });

  const open = (value: string) => {
    setName(value);
    localStorage.setItem('voicebox:game-project', value);
  };
  const edit = (line: Line, changes: Partial<Line>) =>
    run.mutate(() =>
      api(
        `${path}/lines/${encodeURIComponent(line.id)}`,
        send('PUT', { version: line.version, ...changes }),
      ),
    );
  const lines = project.data?.lines ?? [];
  const characters = project.data?.characters ?? [];
  // Each line speaks with the model of its own voice, by the rule of the Speak page: what is shown is what is sent
  const spoken = lines.flatMap((line) => {
    const id = tonesOf(line.character)?.[line.tone];
    const profile = profiles?.find((p) => p.id === id);
    return profile ? [{ line: line.id, voice: voiceOf(line.character), model: modelFor(profile) }] : [];
  });
  const cast = new Set(characters.flatMap((c) => Object.values(tonesOf(c.name) ?? {})));
  const asked = Object.fromEntries(
    (profiles ?? [])
      .filter((p) => cast.has(p.id))
      .map((p) => {
        const { engine, size } = modelFor(p);
        return [p.id, { engine, model_size: size }];
      }),
  );
  const statusOf = (model: SpeechModel) => models?.models.find((m) => m.model_name === model.name);
  const absent = (model?: SpeechModel) => !!model && statusOf(model)?.downloaded === false;
  const nameOf = (model: SpeechModel) => {
    const name = modelLabel(model.engine, model.size);
    return name === model.engine ? (statusOf(model)?.display_name ?? name) : name;
  };
  const main =
    spoken.find((s) => s.model.engine === 'qwen')?.model ?? spoken[0]?.model ?? modelFor(null);
  // what the list of models shows: every voice that speaks with another one is named
  const addedModels = (models?.models ?? []).filter((m) => m.added?.can === 'copy');
  // one removed from Models since is no longer picked
  const pickedHere = isAdded(picked ?? '') && !addedModels.some((m) => m.model_name === picked) ? null : picked;
  const listed = !pickedHere ? main.name : isAdded(pickedHere) ? pickedHere : ttsModelName('qwen', pickedHere);
  const others = [
    ...new Map(
      spoken.filter((s) => s.model.name !== listed).map((s) => [s.model.name, s.model]),
    ).values(),
  ];
  const away = [...new Set([main, ...others])].filter((m) => statusOf(m)?.added?.leaves_pc);
  const voicesWith = (model: SpeechModel) =>
    [...new Set(spoken.filter((s) => s.model.name === model.name).map((s) => s.voice))].join(', ');
  // One missing model at a time is asked for
  const needed = spoken.find((s) => absent(s.model))?.model ?? main;
  const generate = (mode: 'all' | 'changed', ids?: string[]) =>
    run.mutate(async () => {
      const result = await api<{ queued: number; skipped: number }>(
        `${path}/generate`,
        send('POST', { mode, ids, takes, models: asked }),
      );
      toast({ title: t('gameLines.queued', result) });
    });
  const importTable = (file: File) =>
    run.mutate(async () => {
      const form = new FormData();
      form.append('file', file);
      const result = await api<{ added: number; changed: number; rejected: number }>(
        `${path}/import`,
        {
          method: 'POST',
          body: form,
        },
      );
      toast({ title: t('gameLines.imported', result) });
    });

  const readiness = useQuery({
    queryKey: ['game', 'readiness', needed.name],
    queryFn: async () => {
      const response = await fetch(`${base}/system/readiness?speech_model=${encodeURIComponent(needed.name)}`);
      const data: {
        capabilities: {
          id: string;
          state: string;
          size_mb: number | null;
          progress: number | null;
        }[];
      } = await response.json();
      const speech = data.capabilities.find((c) => c.id === 'speech') ?? null;
      // just downloaded: the list of models does not know yet
      if (speech?.state === 'ready' && absent(needed))
        client.invalidateQueries({ queryKey: ['modelStatus'] });
      return speech;
    },
    refetchInterval: (query) => (query.state.data?.state === 'ready' ? false : 2000),
  });
  const model = readiness.data;
  const missingModel =
    !!model && (model.state === 'not_downloaded' || model.state === 'downloading');
  const downloadModel = () =>
    run.mutate(async () => {
      const response = await fetch(
        `${base}/models/download`,
        send('POST', { model_name: needed.name }),
      );
      if (!response.ok)
        throw new Error((await response.json().catch(() => null))?.detail ?? response.statusText);
    });
  const save = (filename: string, extension: string, contents: () => Promise<Blob>) =>
    run.mutate(async () =>
      platform.filesystem.saveFile(filename, await contents(), [
        { name: extension, extensions: [extension] },
      ]),
    );
  const saveTemplate = () =>
    save(
      'game-lines.csv',
      'csv',
      async () =>
        new Blob(['\ufeffid;character;text;tone\ndoor_01;Guard;Halt, who goes there?;neutral\n'], {
          type: 'text/csv',
        }),
    );
  const saveZip = () =>
    save(`${name}.zip`, 'zip', async () => {
      const response = await fetch(`${base}/game${path}/zip?rate=${resample ? 48000 : 24000}`);
      if (!response.ok) throw new Error(response.statusText);
      return response.blob();
    });


  const count = (state: Line['state']) => lines.filter((l) => l.state === state).length;
  const ready = count('ok');
  const making = count('queued');
  const missing = count('todo') + count('stale') + count('failed');
  const needsMe = (l: Line) => l.state === 'failed' || l.state === 'blocked';
  const unnamed = characters
    .filter((c) => !tonesOf(c.name))
    .map((c) => c.name || t('gameLines.noCharacter'));
  const outdated = lines.flatMap((l) => l.takes.filter((take) => take.timbre));

  function voiceOf(character: string) {
    return characters.find((c) => c.name === character)?.voice ?? '';
  }
  function tonesOf(character: string) {
    return voices.data?.find((v) => v.name === voiceOf(character))?.tones;
  }

  /** The sounds already made follow the timbre of their voice, one after the other, without speaking again. */
  const follow = () =>
    run.mutate(async () => {
      stopFollowing.current = false;
      try {
        for (const [done, take] of outdated.entries()) {
          if (stopFollowing.current) break;
          setFollowing({ done, count: outdated.length });
          await apiClient.setTimbre(take.id, take.timbre ?? []);
        }
      } finally {
        setFollowing(null);
        client.invalidateQueries({ queryKey: ['likeness'] });
      }
    });
  const cancelAll = () =>
    run.mutate(async () => {
      await Promise.allSettled(
        lines.flatMap((l) => l.running).map((id) => apiClient.cancelGeneration(id)),
      );
    });
  const create = (projectName: string, table?: object[]) =>
    run.mutate(async () => {
      await api('/projects', send('POST', { name: projectName }));
      if (table) {
        const form = new FormData();
        form.append('file', new File([JSON.stringify(table)], 'example.json'));
        await api(`/projects/${encodeURIComponent(projectName)}/import`, {
          method: 'POST',
          body: form,
        });
        // with a voice at hand, the example is ready to press Generate
        const first = voices.data?.find((v) => v.tones.neutral);
        if (first)
          await api(
            `/projects/${encodeURIComponent(projectName)}/cast`,
            send('PUT', { character: t('gameLines.start.hero'), voice: first.name }),
          );
      }
      open(projectName);
      setNewName('');
      setNaming(false);
    });
  const startExample = () =>
    create(
      t('gameLines.start.exampleName'),
      EXAMPLES.filter((l) => l.tone === 'neutral')
        .slice(0, 12)
        .map(({ id, text, tone }) => ({ id, text, tone, character: t('gameLines.start.hero') })),
    );
  const nameForm = (
    <form
      className="flex flex-wrap gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        create(newName.trim());
      }}
    >
      <Input
        className="h-10 w-60"
        value={newName}
        onChange={(e) => setNewName(e.target.value)}
        placeholder={t('gameLines.newProject')}
        aria-label={t('gameLines.newProject')}
        maxLength={40}
      />
      <Button type="submit" variant="outline" disabled={!newName.trim() || run.isPending}>
        {t('gameLines.create')}
      </Button>
    </form>
  );
  const failure = run.error as (Error & { status?: number }) | null;

  return (
    <div className="h-full space-y-5 overflow-auto py-4 pr-2">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="mr-auto">
          <h1 className="text-2xl">{t('gameLines.title')}</h1>
          <p className="text-muted-foreground">{t('gameLines.help')}</p>
        </div>
        {!!projects.data?.length && (
          <div className="flex flex-wrap items-center gap-2">
            <select
              className={FIELD}
              value={name}
              onChange={(e) => open(e.target.value)}
              aria-label={t('gameLines.project')}
            >
              <option value="">{t('gameLines.project')}</option>
              {projects.data.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
            {!!name && !naming && (
              <Button variant="outline" onClick={() => setNaming(true)}>
                <Plus />
                {t('gameLines.newProjectButton')}
              </Button>
            )}
            {!!name && naming && nameForm}
          </div>
        )}
      </div>

      {failure && (
        <Problem text={failure.status === 409 ? t('gameLines.conflict') : failure.message}>
          <Button variant="outline" onClick={() => run.reset()}>
            {t('gameLines.close')}
          </Button>
        </Problem>
      )}
      {(project.error || projects.error) && (
        <Problem text={(project.error ?? projects.error)?.message ?? ''}>
          <Button
            variant="outline"
            onClick={() => client.invalidateQueries({ queryKey: ['game'] })}
          >
            {t('studio.result.tryAgain')}
          </Button>
        </Problem>
      )}

      {!!name && project.isLoading && <p role="status">{t('gameLines.opening')}</p>}

      {!name && projects.isSuccess && (
        <div className="max-w-2xl divide-y divide-border border-y">
          <section className="space-y-3 py-5">
            <h2 className="font-display text-lg text-white">{t('gameLines.start.example')}</h2>
            <p>{t('gameLines.start.exampleHelp')}</p>
            <Button onClick={startExample} disabled={run.isPending}>
              {t('gameLines.start.make')}
            </Button>
          </section>
          <section className="space-y-3 py-5">
            <h2 className="font-display text-lg text-white">{t('gameLines.start.own')}</h2>
            <p>{t('gameLines.start.ownHelp')}</p>
            {nameForm}
          </section>
        </div>
      )}

      {missingModel && !!name && (
        <output className="flex flex-wrap items-center gap-3 border border-input px-4 py-3">
          <span className="flex-1">
            {t('gameLines.modelMissing', {
              model: nameOf(needed),
              size: ((model?.size_mb ?? 0) / 1000).toFixed(1),
            })}
          </span>
          {model?.state === 'downloading' ? (
            <Progress className="w-40" value={model.progress ?? 0} />
          ) : (
            <Button variant="outline" onClick={downloadModel}>
              {t('gameLines.download')}
            </Button>
          )}
          {needed.offer && (
            <Button onClick={() => needed.offer && pickModel(needed.offer)}>
              {t('studio.useOther', { model: modelLabel(needed.engine, needed.offer) })}
            </Button>
          )}
        </output>
      )}

      {!!name && project.isSuccess && (
        <>
          {!lines.length && <p>{t('gameLines.emptyProject')}</p>}
          {!!lines.length && (
            <section aria-labelledby="cast-title" className="space-y-2">
              <h2 id="cast-title" className="text-xs font-extrabold uppercase tracking-widest text-accent">
                {t('gameLines.cast')}
              </h2>
              <ul className="flex flex-wrap gap-x-8 gap-y-2">
                {characters.map((character) => (
                  <li key={character.name} className="flex items-center gap-2">
                    <label className="flex items-center gap-2">
                      <span className="font-display text-sm">
                        {character.name || t('gameLines.noCharacter')}
                      </span>
                      <select
                        className={cn(
                          FIELD,
                          !tonesOf(character.name) && 'border-2 border-foreground',
                        )}
                        value={character.voice}
                        onChange={(e) =>
                          run.mutate(() =>
                            api(
                              `${path}/cast`,
                              send('PUT', { character: character.name, voice: e.target.value }),
                            ),
                          )
                        }
                      >
                        <option value="">{t('gameLines.choose')}</option>
                        {voices.data?.map((v) => (
                          <option key={v.name}>{v.name}</option>
                        ))}
                      </select>
                    </label>
                    {tonesOf(character.name) && (
                      <Button
                        variant="outline"
                        aria-label={t('gameLines.timbreTitle', { voice: character.voice })}
                        onClick={() => setTimbreOf(character.voice)}
                      >
                        {t('gameLines.timbre')}
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {(!!outdated.length || following) && (
            <output className="flex flex-wrap items-center gap-3 border border-input px-4 py-3">
              <span className="flex-1">
                {following
                  ? t('gameLines.timbreDoing', following)
                  : t('gameLines.timbreOld', { count: outdated.length })}
              </span>
              {following ? (
                <Button
                  variant="outline"
                  onClick={() => {
                    stopFollowing.current = true;
                  }}
                >
                  {t('gameLines.cancel')}
                </Button>
              ) : (
                <Button onClick={follow} disabled={run.isPending}>
                  {t('gameLines.timbreApply')}
                </Button>
              )}
            </output>
          )}

          {!!lines.length && (
            <section className="space-y-3 bg-card p-4">
              <div className="flex flex-wrap items-center gap-3">
                <Button
                  size="lg"
                  variant="sound"
                  className="h-12"
                  disabled={!profiles || missingModel || !missing || run.isPending}
                  onClick={() => generate('changed')}
                >
                  {missing
                    ? t('gameLines.generate', { count: missing })
                    : t(making ? 'gameLines.generateBusy' : 'gameLines.generateNone')}
                </Button>
                <label className="flex items-center gap-2">
                  {t('gameLines.takes')}
                  <select
                    className={FIELD}
                    value={takes}
                    onChange={(e) => setTakes(Number(e.target.value))}
                  >
                    <option>1</option>
                    <option>2</option>
                    <option>3</option>
                  </select>
                </label>
                <label className="flex items-center gap-2">
                  {t('gameLines.model')}
                  <select
                    className={FIELD}
                    value={pickedHere ?? ''}
                    onChange={(e) => pickModel((e.target.value || null) as LinesModel | null)}
                  >
                    <option value="">
                      {pickedHere
                        ? t('gameLines.automatic')
                        : t('gameLines.automaticNow', { model: nameOf(main) })}
                    </option>
                    <option value="1.7B">Qwen 1.7B</option>
                    <option value="0.6B">Qwen 0.6B</option>
                  </select>
                </label>
                <ModelInstead model={main} />
                {missingModel && (
                  <span className="flex items-center gap-2 font-bold">
                    {t(
                      model?.state === 'downloading' ? 'studio.why.downloading' : 'studio.why.model',
                    )}
                    {model?.state === 'not_downloaded' && (
                      <Button size="sm" onClick={downloadModel}>
                        {t('gameLines.download')}
                      </Button>
                    )}
                  </span>
                )}
                <Button variant="outline" className="ml-auto" disabled={!ready} onClick={saveZip}>
                  {t('gameLines.export')}
                </Button>
              </div>
              {others.map((model) => (
                <p key={model.name}>
                  {t('gameLines.otherModel', { names: voicesWith(model), model: nameOf(model) })}
                </p>
              ))}
              {away.map((model) => (
                <p key={model.name} className="font-bold">
                  {t('gameLines.leaves', {
                    names: voicesWith(model),
                    address: statusOf(model)?.added?.address ?? nameOf(model),
                  })}
                </p>
              ))}
              <LargeModelNote large={[main, ...others].some((m) => m.name.endsWith('-1.7B'))} />
              {!!unnamed.length && <p>{t('gameLines.needVoice', { names: unnamed.join(', ') })}</p>}
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <Progress
                  className="h-1.5 w-56"
                  value={(ready / lines.length) * 100}
                  aria-label={t('gameLines.ready', { ready, count: lines.length })}
                />
                <span aria-live="polite" className="tabular-nums">
                  {t('gameLines.ready', { ready, count: lines.length })}
                  {!!making &&
                    `, ${health && !health.model_loaded ? t('gameLines.makingLoad') : t('gameLines.making', { count: making })}`}
                </span>
                {!!making && (
                  <Button size="sm" variant="outline" onClick={cancelAll} disabled={run.isPending}>
                    {t('gameLines.cancel')}
                  </Button>
                )}
                <label className="ml-auto flex items-center gap-2" htmlFor="game-48k">
                  <Checkbox id="game-48k" checked={resample} onCheckedChange={setResample} />
                  {t('gameLines.rate48')}
                </label>
              </div>
            </section>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={fileInput}
              type="file"
              accept=".csv,.json,.tsv,.txt"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) importTable(file);
                e.target.value = '';
              }}
            />
            <Button
              variant={lines.length ? 'outline' : 'default'}
              onClick={() => fileInput.current?.click()}
            >
              {t('gameLines.import')}
            </Button>
            <Button variant="outline" onClick={saveTemplate}>
              {t('gameLines.template')}
            </Button>
            {!!lines.length && (
              <>
                <Button
                  variant="outline"
                  disabled={!profiles || missingModel || !!making || run.isPending}
                  onClick={() => generate('all')}
                >
                  <RefreshCw />
                  {t('gameLines.regenerate')}
                </Button>
                <label className="ml-auto flex items-center gap-2" htmlFor="game-failed">
                  <Checkbox id="game-failed" checked={failedOnly} onCheckedChange={setFailedOnly} />
                  {t('gameLines.filter')}
                </label>
                <p className="w-full text-sm text-muted-foreground">{t('gameLines.again')}</p>
              </>
            )}
          </div>

          {!!lines.length && (
            <ul className="divide-y divide-border border-y">
              {lines
                .filter((l) => !failedOnly || needsMe(l))
                .map((line) => {
                  const tones = tonesOf(line.character);
                  const usable = TONES.find((tone) => tones?.[tone]);
                  return (
                    <li
                      key={line.id}
                      className="grid grid-cols-[40px_minmax(0,1fr)_auto] gap-x-4 gap-y-2 py-3"
                    >
                      <Button
                        size="icon"
                        variant={
                          line.takes.some((take) => take.id === playing) ? 'sound' : 'outline'
                        }
                        disabled={!line.chosen}
                        aria-label={`${t('gameLines.listen')} ${line.id}`}
                        onClick={() =>
                          play(
                            `${base}/audio/${line.chosen}`,
                            line.chosen,
                            null,
                            line.text.slice(0, 50),
                          )
                        }
                      >
                        <Play className="fill-current" />
                      </Button>
                      <div className="min-w-0 space-y-1">
                        <p className="flex flex-wrap gap-x-3 text-sm text-muted-foreground">
                          <span>{line.id}</span>
                          <span>{line.character}</span>
                        </p>
                        <textarea
                          key={line.version}
                          rows={1}
                          className="block w-full resize-none rounded-md border border-transparent bg-transparent py-1 font-semibold text-lg leading-snug [field-sizing:content] hover:border-input focus-visible:border-input focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          defaultValue={line.text}
                          maxLength={500}
                          aria-label={`${t('gameLines.text')} ${line.id}`}
                          onBlur={(e) =>
                            e.target.value !== line.text && edit(line, { text: e.target.value })
                          }
                        />
                        <p
                          className={cn(
                            'text-sm',
                            needsMe(line) ? 'text-destructive' : 'text-muted-foreground',
                          )}
                        >
                          {line.problem || line.state === 'failed'
                            ? t('gameLines.withReason', {
                                state: t(`gameLines.states.${line.state}`),
                                reason:
                                  (!line.problem && line.error) ||
                                  t(`gameLines.problems.${line.problem || 'failed'}`, {
                                    voice: voiceOf(line.character),
                                    tone: line.tone,
                                  }),
                              })
                            : t(`gameLines.states.${line.state}`)}
                          {line.takes.some((take) => take.timbre) && `, ${t('gameLines.oldEffect')}`}
                          {line.chosen && <Likeness base={base} take={line.chosen} />}
                        </p>
                      </div>
                      <div className="flex flex-wrap content-start items-center justify-end gap-2">
                        {['no_tone', 'old_tone'].includes(line.problem) && usable && (
                          <Button size="sm" onClick={() => edit(line, { tone: usable })}>
                            {t('gameLines.useTone', { tone: t(`gameLines.tones.${usable}`) })}
                          </Button>
                        )}
                        <select
                          className={cn(FIELD, 'h-9')}
                          value={line.tone}
                          aria-label={`${t('gameLines.tone')} ${line.id}`}
                          onChange={(e) => edit(line, { tone: e.target.value })}
                        >
                          {!TONES.includes(line.tone as never) && <option>{line.tone}</option>}
                          {TONES.map((tone) => (
                            <option key={tone} value={tone} disabled={!!tones && !tones[tone]}>
                              {t(`gameLines.tones.${tone}`)}
                            </option>
                          ))}
                        </select>
                        {line.state === 'queued' ? (
                          <Button
                            size="sm"
                            variant="outline"
                            aria-label={`${t('gameLines.cancel')} ${line.id}`}
                            onClick={() =>
                              run.mutate(async () => {
                                await Promise.allSettled(
                                  line.running.map((id) => apiClient.cancelGeneration(id)),
                                );
                              })
                            }
                          >
                            {t('gameLines.cancel')}
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={
                              !profiles ||
                              absent(spoken.find((s) => s.line === line.id)?.model) ||
                              line.state === 'blocked' ||
                              run.isPending
                            }
                            aria-label={`${t(line.state === 'ok' ? 'gameLines.newTake' : 'gameLines.one')} ${line.id}`}
                            onClick={() => generate('all', [line.id])}
                          >
                            {t(line.state === 'ok' ? 'gameLines.newTake' : 'gameLines.one')}
                          </Button>
                        )}
                        {line.takes.length > 1 &&
                          line.takes.map((take, index) => (
                            <div
                              key={take.id}
                              className="flex w-full items-center justify-end gap-3"
                            >
                              <label className="flex items-center gap-2 text-sm">
                                <input
                                  type="radio"
                                  className="h-4 w-4 accent-current"
                                  name={`take-${line.id}`}
                                  checked={take.id === line.chosen}
                                  onChange={() => edit(line, { chosen: take.id })}
                                />
                                {t('studio.takes.one', { number: index + 1 })}
                              </label>
                              <Button
                                size="sm"
                                variant={playing === take.id ? 'sound' : 'outline'}
                                className="tabular-nums"
                                aria-label={`${t('gameLines.listen')} ${index + 1} ${line.id}`}
                                onClick={() =>
                                  play(
                                    `${base}/audio/${take.id}`,
                                    take.id,
                                    null,
                                    line.text.slice(0, 50),
                                  )
                                }
                              >
                                <Play className="fill-current" />
                                {take.duration.toFixed(1)} s
                              </Button>
                            </div>
                          ))}
                      </div>
                    </li>
                  );
                })}
            </ul>
          )}

          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              run.mutate(async () => {
                await api(`${path}/lines`, send('POST', draft));
                setDraft({ ...draft, id: '', text: '' });
              });
            }}
          >
            {(['id', 'character', 'text'] as const).map((key) => (
              <Input
                key={key}
                className={key === 'text' ? 'h-10 min-w-60 flex-1' : 'h-10 w-36'}
                value={draft[key]}
                onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
                placeholder={t(`gameLines.${key}`)}
                aria-label={t(`gameLines.${key}`)}
                maxLength={key === 'text' ? 500 : 64}
              />
            ))}
            <Button
              type="submit"
              variant="outline"
              disabled={!draft.id.trim() || !draft.text.trim()}
            >
              <Plus />
              {t('gameLines.addLine')}
            </Button>
          </form>
        </>
      )}

      {timbreOf && (
        <VoiceTimbre
          voice={timbreOf}
          profileId={
            Object.values(voices.data?.find((v) => v.name === timbreOf)?.tones ?? {})[0] ?? ''
          }
          chain={
            profiles?.find(
              (p) =>
                p.id ===
                Object.values(voices.data?.find((v) => v.name === timbreOf)?.tones ?? {})[0],
            )?.effects_chain ?? NATURAL
          }
          onClose={() => setTimbreOf(null)}
          onSave={(chain) =>
            run.mutate(async () => {
              const ids = Object.values(voices.data?.find((v) => v.name === timbreOf)?.tones ?? {});
              await Promise.all(
                ids.map((id) => apiClient.updateProfileEffects(id, chain.length ? chain : null)),
              );
              await client.invalidateQueries({ queryKey: ['profiles'] });
              setTimbreOf(null);
            })
          }
        />
      )}
    </div>
  );
}

const NATURAL: EffectConfig[] = [];

/** The timbre kept with a voice, for every line it speaks. */
function VoiceTimbre({
  voice,
  profileId,
  chain,
  onClose,
  onSave,
}: {
  voice: string;
  profileId: string;
  chain: EffectConfig[];
  onClose: () => void;
  onSave: (chain: EffectConfig[]) => void;
}) {
  const { t } = useTranslation();
  const [wanted, setWanted] = useState(chain);
  // The last sound of this voice, heard with what is being chosen; nothing is written
  const { data: example } = useQuery({
    queryKey: ['history', 'last', profileId],
    queryFn: async () =>
      (await apiClient.listHistory({ profile_id: profileId, limit: 20 })).items.find(
        (sound) => sound.status === 'completed',
      ) ?? null,
  });
  const hear = useMutation({ mutationFn: (sound: HistoryResponse) => listen(sound, wanted) });
  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t('gameLines.timbreTitle', { voice })}</DialogTitle>
          <DialogDescription>{t('gameLines.timbreHelp')}</DialogDescription>
        </DialogHeader>
        <TimbrePanel chain={wanted} onChange={setWanted} voice={voice} />
        {hear.isError && (
          <p role="alert" className="text-destructive">
            {hear.error.message} <DebugButton error={hear.error.message} />
          </p>
        )}
        <DialogFooter>
          <Button
            variant="outline"
            className="mr-auto"
            disabled={!example || hear.isPending}
            title={example ? undefined : t('gameLines.hearNone', { voice })}
            onClick={() => example && hear.mutate(example)}
          >
            <Play className="fill-current" />
            {t('gameLines.hear')}
          </Button>
          <Button variant="outline" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button disabled={sameChain(wanted, chain)} onClick={() => onSave(wanted)}>
            {t('gameLines.timbreSave')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
