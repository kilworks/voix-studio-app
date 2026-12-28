import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from '@tanstack/react-router';
import {
  ArrowLeft,
  Check,
  Download,
  Pause,
  Pencil,
  Play,
  Plus,
  RotateCcw,
  Trash2,
  TriangleAlert,
  X,
} from 'lucide-react';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { formatBytes, formatDuration } from '@/components/SetupWizard/format';
import { Button, buttonVariants } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import { type ClipsJob, type Components, clipsApi, clipsUrl, type Part } from '@/lib/api/clips';
import type { VoiceProfileResponse } from '@/lib/api/types';
import { cn } from '@/lib/utils/cn';
import { useUIStore } from '@/stores/uiStore';

const KINDS = '.mp4,.mkv,.mov,.webm,.mp3,.wav,.m4a,.ogg,.flac';

/** What the person sees, and the stages of the server behind each. */
const STEPS = [
  { id: 'get', stages: [] },
  { id: 'clips', stages: [] },
  { id: 'clean', stages: ['voice_alone'] },
  { id: 'who', stages: ['speech', 'who', 'sounds'] },
  { id: 'words', stages: ['words'] },
  { id: 'trials', stages: ['trials', 'check'] },
  { id: 'listen', stages: [] },
];

/** One sound at a time on this screen. */
function useListen() {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  /** A paused sound keeps its file open on the server, and Windows deletes no open file. */
  const release = () => {
    audio.current?.pause();
    audio.current?.removeAttribute('src');
    audio.current?.load();
    audio.current = null;
    setPlaying(null);
  };
  // biome-ignore lint/correctness/useExhaustiveDependencies: only when the screen is left
  useEffect(() => release, []);
  const listen = (url: string) => {
    release();
    if (playing === url) return;
    const sound = new Audio(url);
    audio.current = sound;
    setPlaying(url);
    setFailed(false);
    sound.onended = () => setPlaying(null);
    sound.play().catch((error) => {
      if (error?.name === 'AbortError') return; // another sound was asked
      console.error('voice from clips: a sound could not be played', error);
      setPlaying(null);
      setFailed(true);
    });
  };
  return { playing, failed, listen, release };
}

type Listen = ReturnType<typeof useListen>;

function ListenButton({ sound, path, name }: { sound: Listen; path: string; name: string }) {
  const { t } = useTranslation();
  const url = clipsUrl(path);
  const on = sound.playing === url;
  return (
    <Button
      variant="outline"
      size="icon"
      className="shrink-0"
      onClick={() => sound.listen(url)}
      aria-label={t(on ? 'clipsVoice.stopSound' : 'clipsVoice.play', { name })}
    >
      {on ? <Pause /> : <Play />}
    </Button>
  );
}

/** What went wrong, what to do, and the button for whoever helps. */
function Failure({ text, code, again }: { text: string; code?: string | null; again?: () => void }) {
  const { t } = useTranslation();
  return (
    <div role="alert" className="space-y-3 border border-destructive p-4 text-destructive">
      <p className="flex gap-3">
        <TriangleAlert className="mt-0.5 size-5 shrink-0" />
        <span>
          {text}
          {code && <span className="block text-sm">{t('clipsVoice.code', { code })}</span>}
        </span>
      </p>
      <div className="flex flex-wrap items-center gap-3 text-foreground">
        {again && (
          <Button onClick={again}>
            <RotateCcw /> {t('clipsVoice.again')}
          </Button>
        )}
        <DebugButton error={text} />
      </div>
    </div>
  );
}

/** The one thing to do now, and what comes next. */
function Now({ title, children, next }: { title: string; children: ReactNode; next?: string }) {
  const { t } = useTranslation();
  return (
    <section className="space-y-4 bg-card p-5" aria-live="polite">
      <h2 className="font-display text-xl text-white">{title}</h2>
      {children}
      {next && (
        <p className="text-sm text-muted-foreground">
          <span className="font-bold text-foreground">{t('clipsVoice.next')}</span> {next}
        </p>
      )}
    </section>
  );
}

export function ClipsVoiceTab() {
  const { t } = useTranslation();
  const client = useQueryClient();
  const navigate = useNavigate();
  const sound = useListen();
  const selectVoice = useUIStore((s) => s.setSelectedVoiceId);
  const files = useRef<HTMLInputElement>(null);
  const [consent, setConsent] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [adding, setAdding] = useState<{ name: string; number: number; count: number } | null>(null);
  const [name, setName] = useState('');
  const [detailed, setDetailed] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [writing, setWriting] = useState<{ id: string; words: string } | null>(null);

  const needed = useQuery({
    queryKey: ['clips', 'components'],
    queryFn: () => clipsApi<Components>('/components'),
    refetchInterval: (query) => (query.state.data?.download?.state === 'running' ? 1000 : false),
  });
  const jobs = useQuery({
    queryKey: ['clips', 'jobs'],
    queryFn: () => clipsApi<ClipsJob[]>(),
    refetchInterval: (query) => (query.state.data?.[0]?.state === 'running' ? 1000 : false),
  });
  const run = useMutation({
    mutationFn: (work: () => Promise<unknown>) => {
      sound.release(); // it may be about to be deleted: Save, Start again, a clip removed
      return work();
    },
    onError: (error) => console.error('voice from clips:', error),
    onSettled: () => client.invalidateQueries({ queryKey: ['clips'] }),
  });

  const job = jobs.data?.[0];
  const path = `/${job?.id}`;
  const kept = job?.clips.filter((c) => !c.refused) ?? [];
  const agreed = consent || !!job?.consent;
  const download = needed.data?.download;
  const missing = needed.data?.components.filter((c) => !c.ready) ?? [];
  const size = formatBytes(needed.data?.bytes_missing ?? 0);
  const about = job ? formatDuration(job.left.seconds) : '';
  const voice = job?.voice;
  const made = job?.state === 'ready' && voice;

  const at = !needed.data?.ready
    ? 0
    : made && voice.line
      ? 6
      : job?.state === 'running'
        ? Math.max(2, STEPS.findIndex((s) => s.stages.includes(job.stage ?? '')))
        : 1;

  const addFiles = (list: FileList | null) => {
    const chosen = [...(list ?? [])];
    if (!chosen.length) return;
    run.mutate(async () => {
      try {
        const id = job?.id ?? (await clipsApi<ClipsJob>('', 'POST')).id;
        for (const [number, file] of chosen.entries()) {
          setAdding({ name: file.name, number: number + 1, count: chosen.length });
          await clipsApi(`/${id}/clips?name=${encodeURIComponent(file.name)}`, 'PUT', file);
          client.invalidateQueries({ queryKey: ['clips', 'jobs'] });
        }
      } finally {
        setAdding(null);
      }
    });
  };
  const start = () => run.mutate(() => clipsApi(`${path}/start`, 'POST', { consent: true }));
  const get = () => run.mutate(() => clipsApi('/components/download', 'POST'));
  const change = (part: string, body: object) =>
    run.mutate(() => clipsApi(`${path}/parts/${part}`, 'PUT', body));
  const save = () =>
    run.mutate(async () => {
      const profile = await clipsApi<VoiceProfileResponse>(`${path}/save`, 'POST', {
        name: name.trim(),
      });
      await client.invalidateQueries({ queryKey: ['profiles'] });
      selectVoice(profile.id);
      navigate({ to: '/voices' });
    });
  const choose = () => files.current?.click();

  const refusal = (why: string) => t(`clipsVoice.refused.${why}`);
  const whyNot = (part: Part) => (part.why_not ? t(`clipsVoice.whyNot.${part.why_not}`) : t('clipsVoice.good'));
  const clipName = (id: string) => job?.clips.find((c) => c.id === id)?.name ?? '';

  if (needed.isPending || jobs.isPending)
    return <p className="py-4 text-muted-foreground">{t('clipsVoice.loading')}</p>;

  const broken = needed.error ?? jobs.error;
  const canStart = !!kept.length && agreed && !adding && !run.isPending;

  let now: ReactNode;
  if (broken) now = <Failure text={broken.message} again={() => client.invalidateQueries({ queryKey: ['clips'] })} />;
  else if (at === 0 && download?.state === 'running')
    now = (
      <Now title={t('clipsVoice.get.running')} next={t('clipsVoice.get.nextClips')}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p>
            {t(`clipsVoice.helper.${download.kind || 'voice_alone'}`)}
            <span className="text-muted-foreground">
              {' '}
              {t('clipsVoice.get.progress', {
                done: formatBytes(download.done),
                total: formatBytes(download.total),
              })}
            </span>
          </p>
          <div className="flex items-center gap-4">
            <span className="font-bold">
              {download.left === null
                ? t('clipsVoice.counting')
                : t('clipsVoice.left', { time: formatDuration(download.left) })}
            </span>
            <Button
              variant="outline"
              onClick={() => run.mutate(() => clipsApi('/components/cancel', 'POST'))}
            >
              <X /> {t('clipsVoice.cancel')}
            </Button>
          </div>
        </div>
        <Progress
          className="h-2"
          value={(100 * download.done) / Math.max(1, download.total)}
          aria-label={t('clipsVoice.get.running')}
        />
        <p className="text-sm text-muted-foreground">{t('clipsVoice.get.resume')}</p>
      </Now>
    );
  else if (at === 0)
    now = (
      <Now title={t('clipsVoice.get.title')} next={t('clipsVoice.get.nextClips')}>
        <p>{t('clipsVoice.get.what')}</p>
        {download?.state === 'failed' && <Failure text={download.error ?? ''} code={download.code} />}
        <div className="flex flex-wrap items-center gap-4">
          <Button size="lg" onClick={get} disabled={run.isPending}>
            <Download />
            {download?.state === 'failed'
              ? t('clipsVoice.again')
              : t(download?.state === 'stopped' ? 'clipsVoice.get.resumeAction' : 'clipsVoice.get.action', { size })}
          </Button>
          <span className="text-sm text-muted-foreground">
            {t('clipsVoice.get.free', { free: formatBytes(needed.data?.bytes_free ?? 0) })}
          </span>
        </div>
      </Now>
    );
  else if (job?.state === 'running')
    now = (
      <Now title={t(`clipsVoice.doing.${job.stage}`)} next={t(`clipsVoice.after.${STEPS[at].id}`)}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p>
            {job.clip
              ? t('clipsVoice.clipOf', {
                  name: clipName(job.clip),
                  number: kept.findIndex((c) => c.id === job.clip) + 1,
                  count: kept.length,
                })
              : t('clipsVoice.allClips')}
          </p>
          <div className="flex items-center gap-4">
            <span className="font-bold">
              {t(job.left.sure ? 'clipsVoice.left' : 'clipsVoice.leftFirst', { time: about })}
            </span>
            <Button
              variant="outline"
              disabled={job.stopping}
              onClick={() => run.mutate(() => clipsApi(`${path}/cancel`, 'POST'))}
            >
              <X /> {t(job.stopping ? 'clipsVoice.stopping' : 'clipsVoice.cancel')}
            </Button>
          </div>
        </div>
        <Progress className="h-2" value={100 * job.left.done} aria-label={t('clipsVoice.progress')} />
        <p className="text-sm text-muted-foreground">{t('clipsVoice.close')}</p>
      </Now>
    );
  else if (made && voice.line)
    now = (
      <Now
        title={t(voice.reasons.length ? 'clipsVoice.weak.title' : 'clipsVoice.done.title')}
        next={t(voice.reasons.length ? 'clipsVoice.weak.next' : 'clipsVoice.done.next')}
      >
        {voice.reasons.map((reason) => (
          <p key={reason} className="flex gap-3 text-destructive">
            <TriangleAlert className="mt-0.5 size-5 shrink-0" /> {t(`clipsVoice.verdict.${reason}`)}
          </p>
        ))}
        <div className="flex flex-wrap items-center gap-4">
          <Button
            size="lg"
            variant={voice.reasons.length ? 'outline' : 'sound'}
            onClick={() => sound.listen(clipsUrl(`${path}/voice`))}
          >
            {sound.playing === clipsUrl(`${path}/voice`) ? <Pause /> : <Play />} {t('clipsVoice.done.listen')}
          </Button>
          <p className="min-w-0 flex-1">"{voice.line}"</p>
          <span className="text-sm text-muted-foreground">{t('clipsVoice.done.synthetic')}</span>
        </div>
        <form
          className="flex flex-wrap items-center gap-3 border-t pt-4"
          onSubmit={(event) => {
            event.preventDefault();
            save();
          }}
        >
          <label htmlFor="clips-voice-name" className="font-bold">
            {t('clipsVoice.done.name')}
          </label>
          <Input
            id="clips-voice-name"
            className="h-12 w-72"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('clipsVoice.done.namePlaceholder')}
            maxLength={100}
          />
          <Button
            type="submit"
            size="lg"
            variant={voice.reasons.length ? 'outline' : 'default'}
            disabled={!name.trim() || run.isPending}
          >
            {t(voice.reasons.length ? 'clipsVoice.weak.save' : 'clipsVoice.done.save')}
          </Button>
          {!!voice.reasons.length && (
            <Button type="button" size="lg" onClick={choose} disabled={run.isPending}>
              <Plus /> {t('clipsVoice.clips.more')}
            </Button>
          )}
        </form>
      </Now>
    );
  else if (made)
    now = (
      <Now title={t('clipsVoice.short.title')} next={t('clipsVoice.short.next')}>
        <p>{t((voice.clean ?? 0) < (voice.needed ?? 0) ? 'clipsVoice.short.why' : 'clipsVoice.short.few', {
            clean: voice.clean,
            needed: voice.needed,
          })}</p>
        <p>{t('clipsVoice.short.add')}</p>
        <Button size="lg" onClick={choose} disabled={run.isPending}>
          <Plus /> {t('clipsVoice.clips.more')}
        </Button>
      </Now>
    );
  else
    now = (
      <Now
        title={t(
          job?.state === 'stopped'
            ? 'clipsVoice.stoppedTitle'
            : job?.state === 'failed'
              ? 'clipsVoice.failedTitle'
              : kept.length
                ? 'clipsVoice.clips.readyTitle'
                : 'clipsVoice.clips.title',
        )}
        next={kept.length ? t('clipsVoice.clips.next', { time: about }) : t('clipsVoice.clips.nextEmpty')}
      >
        {job?.state === 'failed' && <Failure text={job.error ?? ''} code={job.code} again={start} />}
        {job?.state === 'stopped' && <p>{t('clipsVoice.stopped')}</p>}
        {!kept.length && (
          <ul className="list-disc space-y-1 pl-5">
            {(['person', 'length', 'music', 'many'] as const).map((tip) => (
              <li key={tip}>{t(`clipsVoice.clips.tips.${tip}`)}</li>
            ))}
          </ul>
        )}
        <button
          type="button"
          onClick={choose}
          disabled={!!adding}
          className={cn(
            'flex w-full flex-col items-center justify-center gap-2 border-2 border-dashed border-input px-4 transition-colors',
            'hover:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            kept.length ? 'min-h-20' : 'min-h-40',
            dragging && 'border-accent bg-accent/10',
          )}
        >
          <span
            className={
              kept.length || adding ? 'flex items-center gap-2 font-bold' : buttonVariants({ size: 'lg' })
            }
          >
            <Plus className="size-5" />
            {adding
              ? t('clipsVoice.clips.reading', adding)
              : t(kept.length ? 'clipsVoice.clips.more' : 'clipsVoice.clips.drop')}
          </span>
          <span className="text-sm text-muted-foreground">{t('clipsVoice.clips.kinds')}</span>
        </button>
        {!!kept.length && (
          <>
            <label htmlFor="clips-consent" className="flex min-h-12 cursor-pointer items-center gap-3 border border-input px-3 py-2">
              <Checkbox id="clips-consent" className="h-5 w-5" checked={agreed} onCheckedChange={setConsent} disabled={job?.consent} />
              {t('profileForm.consent')}
            </label>
            <div className="flex flex-wrap items-center gap-4">
              {job?.state !== 'failed' && (
                <Button size="lg" onClick={start} disabled={!canStart}>
                  {t(job?.state === 'stopped' ? 'clipsVoice.goOn' : 'clipsVoice.make')}
                </Button>
              )}
              <span className="text-sm text-muted-foreground">
                {agreed
                  ? !!job?.bytes_more && t('clipsVoice.clips.space', { size: formatBytes(job.bytes_more) })
                  : t('profileForm.consentRequired')}
              </span>
            </div>
          </>
        )}
      </Now>
    );

  const parts = job?.parts ?? [];
  const idle = job?.state !== 'running' && !run.isPending;

  return (
    // The whole page takes the files: a drop next to the box would otherwise open the file in the window
    <div
      className="h-full space-y-5 overflow-auto py-4 pr-2"
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        if (at !== 0 && job?.state !== 'running' && !adding) addFiles(e.dataTransfer.files);
      }}
    >
      <input
        ref={files}
        type="file"
        multiple
        accept={KINDS}
        className="hidden"
        aria-label={t('clipsVoice.clips.drop')}
        onChange={(e) => {
          addFiles(e.target.files);
          e.target.value = '';
        }}
      />
      <header className="flex flex-wrap items-start gap-3">
        <div className="mr-auto">
          <h1 className="text-2xl">{t('clipsVoice.title')}</h1>
          <p className="text-muted-foreground">{t('clipsVoice.help')}</p>
        </div>
        {at > 0 && !!parts.length && idle && (
          <Button variant="outline" aria-pressed={detailed} onClick={() => setDetailed(!detailed)}>
            {t(detailed ? 'clipsVoice.simple' : 'clipsVoice.detailed')}
          </Button>
        )}
        {at > 0 && job && idle && !!job.clips.length && (
          <Button
            variant="outline"
            onClick={() => {
              if (!leaving) return setLeaving(true);
              setLeaving(false);
              setConsent(false);
              run.mutate(() => clipsApi(path, 'DELETE'));
            }}
            onBlur={() => setLeaving(false)}
          >
            <RotateCcw /> {t(leaving ? 'clipsVoice.startAgainSure' : 'clipsVoice.startAgain')}
          </Button>
        )}
        <Button variant="ghost" asChild>
          <Link to="/voices">
            <ArrowLeft /> {t('clipsVoice.back')}
          </Link>
        </Button>
      </header>

      {run.error && <Failure text={run.error.message} />}
      {sound.failed && <Failure text={t('clipsVoice.soundFailed')} />}
      {now}

      <div className="grid gap-6 min-[900px]:grid-cols-[240px_minmax(0,1fr)]">
        <ol className="space-y-1">
          {STEPS.map((step, i) => (
            <li
              key={step.id}
              aria-current={i === at ? 'step' : undefined}
              className={cn('flex items-center gap-3 rounded-md px-2 py-2', i === at ? 'bg-muted' : 'text-muted-foreground')}
            >
              <span
                className={cn(
                  'flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-bold',
                  i < at && 'border-accent text-accent',
                  i === at && 'border-accent bg-accent text-accent-foreground',
                  i > at && 'border-input',
                )}
              >
                {i < at ? <Check className="size-3.5" aria-label={t('clipsVoice.stepDone')} /> : i + 1}
              </span>
              <span className={cn('font-bold', i <= at && 'text-foreground')}>{t(`clipsVoice.steps.${step.id}`)}</span>
            </li>
          ))}
        </ol>

        <div className="min-w-0 space-y-6">
          {at === 0 && (
            <section>
              <h3 className="border-b pb-2 text-sm font-extrabold uppercase tracking-wide text-accent">
                {t('clipsVoice.get.list')}
              </h3>
              <ul className="divide-y">
                {(download?.state === 'running' ? needed.data?.components.filter((c) => c.bytes) : missing)?.map((c) => (
                  <li key={c.kind} className="flex items-center gap-4 py-3">
                    <div className="min-w-0 flex-1">
                      <p className="font-bold">{t(`clipsVoice.helper.${c.kind}`)}</p>
                      <p className="text-sm text-muted-foreground">{t(`clipsVoice.helperDoes.${c.kind}`)}</p>
                    </div>
                    <span className="text-sm text-muted-foreground">
                      {c.ready ? t('clipsVoice.get.here') : formatBytes(c.bytes)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {at > 0 && detailed && idle && !!parts.length && (
            <>
              {(job?.people?.length ?? 0) > 1 && (
                <section>
                  <h3 className="border-b pb-2 text-sm font-extrabold uppercase tracking-wide text-accent">
                    {t('clipsVoice.people.title')}
                  </h3>
                  <ul className="divide-y">
                    {job?.people?.map((person) => {
                      const label = t('clipsVoice.people.name', { number: person.number + 1 });
                      return (
                        <li key={person.number} className="flex items-center gap-4 py-3">
                          <ListenButton sound={sound} path={`${path}/parts/${person.example}`} name={label} />
                          <div className="min-w-0 flex-1">
                            <p className="font-bold">{label}</p>
                            <p className="text-sm text-muted-foreground">
                              {t('clipsVoice.people.talks', { time: formatDuration(person.seconds), count: person.clips })}
                            </p>
                          </div>
                          {person.number === job.person ? (
                            <span className="flex items-center gap-2 font-bold text-accent">
                              <Check className="size-4" /> {t('clipsVoice.people.chosen')}
                            </span>
                          ) : (
                            <Button
                              variant="outline"
                              onClick={() => run.mutate(() => clipsApi(`${path}/person`, 'PUT', { number: person.number }))}
                            >
                              {t('clipsVoice.people.choose')}
                            </Button>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </section>
              )}
              <section>
                <h3 className="border-b pb-2 text-sm font-extrabold uppercase tracking-wide text-accent">
                  {t('clipsVoice.parts.title')}
                </h3>
                <ul className="divide-y">
                  {parts.map((part) => {
                    const inside = part.asked ?? part.why_not === null;
                    const label = part.words || t('clipsVoice.parts.noWords');
                    return (
                      <li key={part.id} className="flex flex-wrap items-center gap-4 py-3">
                        <ListenButton sound={sound} path={`${path}/parts/${part.id}`} name={label} />
                        <div className="min-w-0 flex-1">
                          {writing?.id === part.id ? (
                            <form
                              className="flex gap-2"
                              onSubmit={(event) => {
                                event.preventDefault();
                                change(part.id, { words: writing.words });
                                setWriting(null);
                              }}
                            >
                              <Input
                                autoFocus
                                value={writing.words}
                                maxLength={1000}
                                onChange={(e) => setWriting({ id: part.id, words: e.target.value })}
                                onKeyDown={(e) => e.key === 'Escape' && setWriting(null)}
                                aria-label={t('clipsVoice.parts.words')}
                              />
                              <Button type="submit">{t('clipsVoice.parts.keep')}</Button>
                            </form>
                          ) : (
                            <p className={cn('font-bold', !part.words && 'text-muted-foreground')}>{label}</p>
                          )}
                          <p className="text-sm text-muted-foreground">
                            {clipName(part.clip)}, {part.seconds.toFixed(1)} s.{' '}
                            <span className={part.used ? 'text-accent' : 'text-foreground'}>
                              {part.used ? t('clipsVoice.parts.used') : whyNot(part)}
                            </span>
                          </p>
                        </div>
                        <Button
                          variant="outline"
                          onClick={() => setWriting({ id: part.id, words: part.words ?? '' })}
                        >
                          <Pencil /> {t('clipsVoice.parts.words')}
                        </Button>
                        <Button variant="outline" onClick={() => change(part.id, { use: !inside })}>
                          {t(inside ? 'clipsVoice.parts.takeOut' : 'clipsVoice.parts.use')}
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              </section>
            </>
          )}

          {at > 0 && !!job?.clips.length && (
            <section>
              <h3 className="border-b pb-2 text-sm font-extrabold uppercase tracking-wide text-accent">
                {t('clipsVoice.clips.list')}
              </h3>
              <ul className="divide-y">
                {job.clips.map((clip) => (
                  <li key={clip.id} className="flex flex-wrap items-center gap-4 py-3">
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-bold">{clip.name}</p>
                      <p className={cn('text-sm', clip.refused ? 'text-destructive' : 'text-muted-foreground')}>
                        {clip.refused ? refusal(clip.refused) : formatDuration(clip.seconds)}
                      </p>
                    </div>
                    {!clip.refused && (
                      <>
                        {(['before', 'after'] as const)
                          .filter((when) => when === 'before' || clip.done.includes('voice_alone'))
                          .map((when) => {
                            const url = clipsUrl(`${path}/clips/${clip.id}/${when}`);
                            return (
                              <Button
                                key={when}
                                variant="outline"
                                onClick={() => sound.listen(url)}
                                aria-label={t(`clipsVoice.clips.${when}Of`, { name: clip.name })}
                              >
                                {sound.playing === url ? <Pause /> : <Play />} {t(`clipsVoice.clips.${when}`)}
                              </Button>
                            );
                          })}
                      </>
                    )}
                    {job.state === 'new' && !adding && (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={t('clipsVoice.clips.remove', { name: clip.name })}
                        onClick={() => run.mutate(() => clipsApi(`${path}/clips/${clip.id}`, 'DELETE'))}
                      >
                        <Trash2 />
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
