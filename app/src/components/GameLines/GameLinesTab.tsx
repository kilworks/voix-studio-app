import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Play, Plus } from 'lucide-react';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useToast } from '@/components/ui/use-toast';
import { usePlayerStore } from '@/stores/playerStore';
import { TONES } from '@/lib/tones';
import { usePlatform } from '@/platform/PlatformContext';
import { useServerStore } from '@/stores/serverStore';
import { useUIStore } from '@/stores/uiStore';
import { useServerHealth } from '@/lib/hooks/useServer';

const FIELD = 'h-9 rounded-md border border-input bg-background px-2 text-sm';

interface Line {
  id: string;
  character: string;
  text: string;
  tone: string;
  version: number;
  state: 'todo' | 'queued' | 'ok' | 'failed' | 'stale' | 'blocked';
  problem: string;
  chosen: string;
  takes: { id: string; duration: number }[];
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
    <span className={result.data.level === 'far' ? 'block text-xs text-destructive' : 'block text-xs text-muted-foreground'}>
      {t(`gameLines.likeness.${result.data.level}`)}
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
  const [draft, setDraft] = useState({ id: '', character: '', text: '' });
  const [name, setName] = useState(() => localStorage.getItem('voicebox:game-project') ?? '');
  const [newName, setNewName] = useState('');
  const [takes, setTakes] = useState(1);
  const recommended = useUIStore((s) => s.selectedModelSize);
  const [chosenSize, setModelSize] = useState('');
  const modelSize = chosenSize || (recommended === '0.6B' ? '0.6B' : '1.7B');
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

  const projects = useQuery({ queryKey: ['game', 'projects'], queryFn: () => api<string[]>('/projects') });
  const voices = useQuery({ queryKey: ['game', 'voices'], queryFn: () => api<Voice[]>('/voices') });
  const project = useQuery({
    queryKey: ['game', 'project', name],
    queryFn: () => api<Project>(path),
    enabled: !!name,
    refetchInterval: (query) => (query.state.data?.lines.some((l) => l.state === 'queued') ? 1000 : false),
  });

  const run = useMutation({
    mutationFn: (work: () => Promise<unknown>) => work(),
    onError: (error: Error & { status?: number }) =>
      toast({
        title: error.status === 409 ? t('gameLines.conflict') : error.message,
        variant: 'destructive',
      }),
    onSettled: () => client.invalidateQueries({ queryKey: ['game'] }),
  });

  const open = (value: string) => {
    setName(value);
    localStorage.setItem('voicebox:game-project', value);
  };
  const edit = (line: Line, changes: Partial<Line>) =>
    run.mutate(() =>
      api(`${path}/lines/${encodeURIComponent(line.id)}`, send('PUT', { version: line.version, ...changes })),
    );
  const generate = (mode: 'all' | 'changed', ids?: string[]) =>
    run.mutate(async () => {
      const result = await api<{ queued: number; skipped: number }>(
        `${path}/generate`,
        send('POST', { mode, ids, takes, model_size: modelSize }),
      );
      toast({ title: t('gameLines.queued', result) });
    });
  const importTable = (file: File) =>
    run.mutate(async () => {
      const form = new FormData();
      form.append('file', file);
      const result = await api<{ added: number; changed: number; rejected: number }>(`${path}/import`, {
        method: 'POST',
        body: form,
      });
      toast({ title: t('gameLines.imported', result) });
    });

  const modelName = `qwen-tts-${modelSize}`;
  const readiness = useQuery({
    queryKey: ['game', 'readiness', modelName],
    queryFn: async () => {
      const response = await fetch(`${base}/system/readiness?speech_model=${modelName}`);
      const data: {
        capabilities: { id: string; state: string; size_mb: number | null; progress: number | null }[];
      } = await response.json();
      return data.capabilities.find((c) => c.id === 'speech') ?? null;
    },
    refetchInterval: (query) => (query.state.data?.state === 'ready' ? false : 2000),
  });
  const model = readiness.data;
  const missingModel = !!model && (model.state === 'not_downloaded' || model.state === 'downloading');
  const downloadModel = () =>
    run.mutate(async () => {
      await fetch(`${base}/models/download`, send('POST', { model_name: modelName }));
    });
  const save = (filename: string, extension: string, contents: () => Promise<Blob>) =>
    run.mutate(async () =>
      platform.filesystem.saveFile(filename, await contents(), [{ name: extension, extensions: [extension] }]),
    );
  const saveTemplate = () =>
    save('modele-repliques.csv', 'csv', async () =>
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

  const lines = project.data?.lines ?? [];
  const ready = lines.filter((l) => l.state === 'ok').length;
  const tonesOf = (character: string) => {
    const cast = project.data?.characters.find((c) => c.name === character)?.voice;
    return voices.data?.find((v) => v.name === cast)?.tones ?? {};
  };

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div>
        <h1 className="text-2xl font-bold">{t('gameLines.title')}</h1>
        <p className="text-sm text-muted-foreground">{t('gameLines.help')}</p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <select className={FIELD} value={name} onChange={(e) => open(e.target.value)} aria-label={t('gameLines.project')}>
          <option value="">{t('gameLines.project')}</option>
          {projects.data?.map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            run.mutate(async () => {
              await api('/projects', send('POST', { name: newName }));
              open(newName.trim());
              setNewName('');
            });
          }}
        >
          <Input
            className="h-9 w-52"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder={t('gameLines.newProject')}
            maxLength={40}
          />
          <Button type="submit" variant="outline" size="sm" disabled={!newName.trim()}>
            {t('gameLines.create')}
          </Button>
        </form>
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
        <Button size="sm" variant="outline" disabled={!name} onClick={() => fileInput.current?.click()}>
          {t('gameLines.import')}
        </Button>
        <Button size="sm" variant="ghost" onClick={saveTemplate}>
          <Download className="mr-1.5 h-3.5 w-3.5" />
          {t('gameLines.template')}
        </Button>
      </div>

      {!!name && (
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
              className={key === 'text' ? 'h-9 w-80' : 'h-9 w-40'}
              value={draft[key]}
              onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
              placeholder={t(`gameLines.${key}`)}
              aria-label={t(`gameLines.${key}`)}
              maxLength={key === 'text' ? 500 : 64}
            />
          ))}
          <Button type="submit" size="sm" variant="outline" disabled={!draft.id.trim() || !draft.text.trim()}>
            <Plus className="mr-1.5 h-3.5 w-3.5" />
            {t('gameLines.addLine')}
          </Button>
        </form>
      )}

      {missingModel && (
        <output className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-sm">
          <span className="flex-1">
            {t('gameLines.modelMissing', { model: modelSize, size: ((model?.size_mb ?? 0) / 1000).toFixed(1) })}
          </span>
          {model?.state === 'downloading' ? (
            <Progress className="w-40" value={model.progress ?? 0} />
          ) : (
            <Button size="sm" onClick={downloadModel}>
              {t('gameLines.download')}
            </Button>
          )}
        </output>
      )}

      {lines.some((l) => l.state === 'queued') && health && !health.model_loaded && (
        <p role="status" className="text-sm text-amber-600">
          {t('gameLines.reloading')}
        </p>
      )}

      {!lines.length && <p className="text-muted-foreground">{t('gameLines.empty')}</p>}

      {!!lines.length && (
        <>
          <fieldset className="flex flex-wrap gap-4 rounded-md border p-3">
            <legend className="px-1 text-sm font-medium">{t('gameLines.cast')}</legend>
            {project.data?.characters.map((character) => (
              <label key={character.name} className="flex items-center gap-2 text-sm">
                {character.name || t('gameLines.noCharacter')}
                <select
                  className={FIELD}
                  value={character.voice}
                  onChange={(e) =>
                    run.mutate(() =>
                      api(`${path}/cast`, send('PUT', { character: character.name, voice: e.target.value })),
                    )
                  }
                >
                  <option value="">{t('gameLines.choose')}</option>
                  {voices.data?.map((v) => (
                    <option key={v.name}>{v.name}</option>
                  ))}
                </select>
              </label>
            ))}
          </fieldset>

          <div className="flex flex-wrap items-center gap-3 text-sm">
            <label className="flex items-center gap-2">
              {t('gameLines.takes')}
              <select className={FIELD} value={takes} onChange={(e) => setTakes(Number(e.target.value))}>
                <option>1</option>
                <option>2</option>
                <option>3</option>
              </select>
            </label>
            <label className="flex items-center gap-2">
              {t('gameLines.model')}
              <select className={FIELD} value={modelSize} onChange={(e) => setModelSize(e.target.value)}>
                <option value="1.7B">Qwen 1.7B</option>
                <option value="0.6B">Qwen 0.6B</option>
              </select>
            </label>
            <Button size="sm" disabled={missingModel} onClick={() => generate('changed')}>
              {t('gameLines.generate')}
            </Button>
            <Button size="sm" variant="outline" disabled={missingModel} onClick={() => generate('all')}>
              {t('gameLines.regenerate')}
            </Button>
            <label className="flex items-center gap-2" htmlFor="game-48k">
              <Checkbox id="game-48k" checked={resample} onCheckedChange={setResample} />
              {t('gameLines.rate48')}
            </label>
            <Button size="sm" variant="outline" disabled={!ready} onClick={saveZip}>
              {t('gameLines.export')}
            </Button>
          </div>

          <div className="flex items-center gap-3 text-sm">
            <Progress className="w-64" value={(ready / lines.length) * 100} />
            <span aria-live="polite">
              {ready} / {lines.length}
            </span>
            <label className="flex items-center gap-2" htmlFor="game-failed">
              <Checkbox id="game-failed" checked={failedOnly} onCheckedChange={setFailedOnly} />
              {t('gameLines.filter')}
            </label>
          </div>

          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t('gameLines.id')}</TableHead>
                <TableHead>{t('gameLines.character')}</TableHead>
                <TableHead className="w-1/3">{t('gameLines.text')}</TableHead>
                <TableHead>{t('gameLines.tone')}</TableHead>
                <TableHead className="min-w-52">{t('gameLines.state')}</TableHead>
                <TableHead>{t('gameLines.take')}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {lines
                .filter((l) => !failedOnly || l.state === 'failed')
                .map((line) => {
                  const tones = tonesOf(line.character);
                  const cast = Object.keys(tones).length > 0;
                  return (
                    <TableRow key={line.id}>
                      <TableCell className="font-medium">{line.id}</TableCell>
                      <TableCell>{line.character}</TableCell>
                      <TableCell>
                        <Input
                          key={line.version}
                          className="h-9"
                          defaultValue={line.text}
                          maxLength={500}
                          aria-label={`${t('gameLines.text')} ${line.id}`}
                          onBlur={(e) => e.target.value !== line.text && edit(line, { text: e.target.value })}
                        />
                      </TableCell>
                      <TableCell>
                        <select
                          className={FIELD}
                          value={line.tone}
                          aria-label={`${t('gameLines.tone')} ${line.id}`}
                          onChange={(e) => edit(line, { tone: e.target.value })}
                        >
                          {!TONES.includes(line.tone as never) && <option>{line.tone}</option>}
                          {TONES.map((tone) => (
                            <option key={tone} value={tone} disabled={cast && !tones[tone]}>
                              {t(`gameLines.tones.${tone}`)}
                            </option>
                          ))}
                        </select>
                      </TableCell>
                      <TableCell>
                        {/* the technical message stays in the tooltip, never in the cell */}
                        <span
                          className={line.state === 'failed' || line.state === 'blocked' ? 'text-destructive' : ''}
                          title={line.error || undefined}
                        >
                          {line.problem || line.state === 'failed'
                            ? t('gameLines.withReason', {
                                state: t(`gameLines.states.${line.state}`),
                                reason: t(`gameLines.problems.${line.problem || 'failed'}`),
                              })
                            : t(`gameLines.states.${line.state}`)}
                        </span>
                        {line.chosen && <Likeness base={base} take={line.chosen} />}
                      </TableCell>
                      <TableCell>
                        {line.takes.map((take, index) => (
                          <div key={take.id} className="flex items-center gap-2">
                            <input
                              type="radio"
                              name={`take-${line.id}`}
                              checked={take.id === line.chosen}
                              onChange={() => edit(line, { chosen: take.id })}
                              aria-label={`${t('gameLines.take')} ${index + 1} ${line.id}`}
                            />
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-8 gap-1.5 tabular-nums"
                              aria-label={`${t('gameLines.listen')} ${index + 1} ${line.id}`}
                              onClick={() => play(`${base}/audio/${take.id}`, take.id, null, line.text.slice(0, 50))}
                            >
                              <Play className="h-3.5 w-3.5" />
                              {take.duration.toFixed(1)} s
                            </Button>
                          </div>
                        ))}
                      </TableCell>
                    </TableRow>
                  );
                })}
            </TableBody>
          </Table>
        </>
      )}
    </div>
  );
}
