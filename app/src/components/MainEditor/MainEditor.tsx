import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Redo2, Undo2 } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { EngineModelSelector, ModelInstead } from '@/components/Generation/EngineModelSelector';
import { LargeModelNote } from '@/components/Generation/LargeModelNote';
import { LeavesPc } from '@/components/ModelsTab/LeavesPc';
import { GetCapability } from '@/components/Readiness/ReadinessBanner';
import { ExampleLines, useExamplePlayer } from '@/components/Studio/ExampleLines';
import { Problem, Result } from '@/components/Studio/Result';
import { Sounds } from '@/components/Studio/Sounds';
import { TimbrePanel } from '@/components/Studio/TimbrePanel';
import { type Voice, Voices } from '@/components/Studio/Voices';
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
import { Form, FormItem } from '@/components/ui/form';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useToast } from '@/components/ui/use-toast';
import { ProfileForm } from '@/components/VoiceProfiles/ProfileForm';
import { apiClient } from '@/lib/api/client';
import type { HistoryResponse, VoiceProfileResponse } from '@/lib/api/types';
import { modelLabel } from '@/lib/constants/engines';
import { useGenerationForm } from '@/lib/hooks/useGenerationForm';
import { useImportProfile, useProfiles } from '@/lib/hooks/useProfiles';
import { isCapabilityUsable, useReadiness } from '@/lib/hooks/useReadiness';
import { useServerHealth } from '@/lib/hooks/useServer';
import { sameChain } from '@/lib/timbre';
import { groupVoices, TONES, type Tone } from '@/lib/tones';
import { cn } from '@/lib/utils/cn';
import { useStudioStore } from '@/stores/studioStore';
import { useUIStore } from '@/stores/uiStore';

const MAX_TEXT = 500;
const NO_CHAIN: [] = [];

/** One line, one voice, one sound: everything needed is on this screen, in the order it is used. */
export function MainEditor() {
  const { t } = useTranslation();
  const { toast } = useToast();
  const client = useQueryClient();
  const selectedId = useUIStore((s) => s.selectedProfileId);
  const pickModel = useUIStore((s) => s.pickModel);
  const {
    text,
    setText,
    chain: chosenChain,
    past,
    future,
    change,
    undo,
    redo,
    setTakes,
    forgetAsked,
    shown,
    show,
  } = useStudioStore();
  const textBox = useRef<HTMLTextAreaElement>(null);
  const [takeCount, setTakeCount] = useState(1);
  const [side, setSide] = useState('examples');
  const [importing, setImporting] = useState(false);

  const { data: profiles, isLoading, error: voicesError, refetch } = useProfiles();
  const voices = groupVoices(profiles ?? []).map(({ name, tones }) => ({ name, tones }) as Voice);
  const profile = profiles?.find((p) => p.id === selectedId);
  const voice = voices.find(({ tones }) => Object.values(tones).some((p) => p.id === selectedId));
  const tone = (Object.keys(voice?.tones ?? {}) as Tone[]).find(
    (name) => voice?.tones[name]?.id === selectedId,
  );
  const chain = useMemo(
    () => chosenChain ?? profile?.effects_chain ?? NO_CHAIN,
    [chosenChain, profile],
  );

  const [refused, setRefused] = useState<string | null>(null);
  const { form, model, handleSubmit, isPending } = useGenerationForm({
    keepText: true,
    getEffectsChain: () => chain,
    onSuccess: (_last, all) => setTakes(all),
    onRefused: setRefused,
  });
  const { isError: serverDown } = useServerHealth();
  const speech = useReadiness().get('speech');
  const modelMissing = !isCapabilityUsable(speech);
  const cannotSpeak = serverDown
    ? t('studio.why.server')
    : !voices.length
      ? t('studio.why.voice')
      : modelMissing
        ? t(
            speech?.waiting
              ? 'studio.why.waiting'
              : speech?.state === 'downloading'
                ? 'studio.why.downloading'
                : speech?.state === 'error'
                  ? 'readiness.reason.error'
                  : 'studio.why.model',
            { capability: t('readiness.capability.speech') },
          )
        : '';
  const why =
    cannotSpeak ||
    (!profile && t('studio.why.choose')) ||
    (text.trim()
      ? text.length > MAX_TEXT
        ? t('studio.why.long', { max: MAX_TEXT })
        : ''
      : t('studio.why.text'));

  // An engine that stopped is the problem to solve: the older one says nothing useful any more
  useEffect(() => {
    if (serverDown) setRefused(null);
  }, [serverDown]);

  const generate = () => {
    if (why || isPending) return;
    setRefused(null);
    forgetAsked();
    handleSubmit({ ...form.getValues(), text: text.trim(), language: 'en' }, selectedId, takeCount);
  };

  const player = useExamplePlayer();

  const retune = (next: Parameters<typeof change>[0]) => change(next, profile?.effects_chain);

  const saveForVoice = useMutation({
    mutationFn: () =>
      Promise.all(
        (Object.values(voice?.tones ?? {}) as VoiceProfileResponse[]).map((p) =>
          apiClient.updateProfileEffects(p.id, chain.length ? chain : null),
        ),
      ),
    onError: (error: Error) =>
      toast({
        title: t('studio.timbre.notSaved'),
        description: error.message,
        variant: 'destructive',
      }),
    onSettled: () => client.invalidateQueries({ queryKey: ['profiles'] }),
  });
  const saved = sameChain(profile?.effects_chain, chain);

  const openSound = (sound: HistoryResponse) => {
    const heard = sound.versions?.find((v) => v.is_default);
    setText(sound.text);
    setRefused(null);
    if (profiles?.some((p) => p.id === sound.profile_id)) {
      // one that failed has no version: what was asked for it
      const own = heard ? (heard.effects_chain ?? []) : (sound.effects_chain ?? null);
      change({ profileId: sound.profile_id, chain: own }, profile?.effects_chain);
      setTakes([sound.id]);
    }
    textBox.current?.focus();
  };

  const addTone = (missing: Tone) => {
    const ui = useUIStore.getState();
    ui.setEditingProfileId(null);
    ui.setProfileFormDraft({
      name: `${voice?.name} (${missing})`,
      description: '',
      language: 'en',
      personality: '',
      referenceText: '',
      sampleMode: 'upload',
    });
    ui.setProfileDialogOpen(true);
  };

  // Undo and redo from the keyboard, except in a field, which has its own
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (
        !(e.ctrlKey || e.metaKey) ||
        (e.target as HTMLElement)?.closest?.('input, textarea, [role=dialog]')
      )
        return;
      const key = e.key.toLowerCase();
      if (key !== 'z' && key !== 'y') return;
      e.preventDefault();
      if (key === 'y' || e.shiftKey) redo();
      else undo();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [undo, redo]);

  const absent = voice ? TONES.filter((name) => !voice.tones[name]) : [];
  const toneNames = absent.map((name) => t(`gameLines.tones.${name}`)).join(t('studio.tone.and'));

  return (
    <Form {...form}>
      <h1 className="pb-2 pt-1 text-2xl leading-none">{t('studio.title')}</h1>
      <div
        className={cn(
          'grid min-h-0 flex-1 auto-rows-max grid-cols-[208px_minmax(0,1fr)] gap-5 overflow-y-auto pb-1 pr-2',
          'min-[1080px]:auto-rows-fr min-[1080px]:grid-cols-[208px_minmax(0,1fr)_320px] min-[1080px]:overflow-hidden min-[1080px]:pr-0',
        )}
      >
        <Voices
          voices={voices}
          loading={isLoading}
          selectedId={selectedId}
          onSelect={(id) => change({ profileId: id, chain: null }, profile?.effects_chain)}
          listenBlocked={!!cannotSpeak || player.isPending}
          player={player}
          onImport={() => setImporting(true)}
        />

        <div className="min-w-0 space-y-3 min-[1080px]:min-h-0 min-[1080px]:overflow-y-auto min-[1080px]:pr-2">
          {voicesError && (
            <p role="alert">
              {t('studio.voices.failed')}{' '}
              <Button size="sm" variant="outline" onClick={() => refetch()}>
                {t('studio.result.tryAgain')}
              </Button>
            </p>
          )}

          {/* The dialogue box: what is typed looks like what the character will say */}
          <section aria-label={t('studio.line.label')}>
            <p
              className={cn(
                '-mb-px ml-4 w-fit max-w-[80%] truncate rounded-t-md border border-b-0 border-accent bg-card px-3 py-1.5 font-display text-base leading-tight',
                voice ? 'text-accent' : 'text-muted-foreground',
              )}
            >
              {voice?.name ?? t('studio.voices.nobody')}
            </p>
            <form
              className="space-y-2 rounded-t-lg border border-accent bg-card px-4 py-3"
              onSubmit={(e) => {
                e.preventDefault();
                generate();
              }}
            >
              <textarea
                ref={textBox}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                    e.preventDefault();
                    generate();
                  }
                }}
                rows={2}
                aria-label={t('studio.line.label')}
                aria-describedby="line-why"
                placeholder={t('studio.line.placeholder', {
                  voice: voice?.name ?? t('studio.line.someone'),
                })}
                className="block w-full resize-none rounded-md bg-transparent text-2xl font-bold leading-snug text-white placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-4 focus-visible:ring-offset-card"
              />
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <div
                  role="group"
                  aria-label={t('studio.tone.label')}
                  className="flex flex-wrap gap-1"
                >
                  {TONES.map((name) => {
                    const target = voice?.tones[name];
                    return (
                      <button
                        key={name}
                        type="button"
                        aria-pressed={name === tone}
                        disabled={!target}
                        title={
                          target || !voice
                            ? undefined
                            : t('studio.tone.missing', {
                                voice: voice.name,
                                tones: t(`gameLines.tones.${name}`),
                              })
                        }
                        aria-describedby={target ? undefined : 'tone-missing'}
                        onClick={() =>
                          target &&
                          name !== tone &&
                          retune({ profileId: target.id, chain: chosenChain })
                        }
                        className={cn(
                          'h-10 rounded-md border px-3 text-xs font-extrabold uppercase tracking-wide focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 ring-offset-card',
                          name === tone
                            ? 'border-accent bg-accent text-accent-foreground'
                            : 'border-input enabled:hover:border-accent',
                          !target && 'border-dashed text-muted-foreground',
                        )}
                      >
                        {t(`gameLines.tones.${name}`)}
                      </button>
                    );
                  })}
                </div>
                {/* The count matters only near the limit */}
                {text.length >= MAX_TEXT - 100 && (
                  <span
                    className={cn(
                      'text-sm tabular-nums',
                      text.length > MAX_TEXT ? 'font-semibold' : 'text-muted-foreground',
                    )}
                  >
                    {text.length}/{MAX_TEXT}
                  </span>
                )}
                <Button
                  type="submit"
                  variant="sound"
                  size="lg"
                  className="ml-auto h-12 min-w-44"
                  disabled={!!why || isPending}
                >
                  {t(isPending ? 'studio.sending' : 'studio.generate')}
                </Button>
              </div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
                {!!absent.length && voice && (
                  <p id="tone-missing">
                    {t('studio.tone.missing', { voice: voice.name, tones: toneNames })}{' '}
                    <button
                      type="button"
                      className="underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      onClick={() => addTone(absent[0])}
                    >
                      {t('studio.tone.add')}
                    </button>
                  </p>
                )}
                <p id="line-why" role="status" className="empty:mt-0! font-bold text-foreground">
                  {why}
                </p>
                {!serverDown && !voices.length && !isLoading && (
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => useUIStore.getState().setProfileDialogOpen(true)}
                  >
                    {t('studio.voices.add')}
                  </Button>
                )}
                {!serverDown && !!voices.length && modelMissing && speech && (
                  <GetCapability capability={speech} />
                )}
                {modelMissing && model.offer && (
                  <button
                    type="button"
                    className="font-bold text-accent underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    onClick={() =>
                      pickModel({ voiceId: selectedId, engine: model.engine, size: model.offer })
                    }
                  >
                    {t('studio.useOther', { model: modelLabel(model.engine, model.offer) })}
                  </button>
                )}
              </div>
            </form>
            <div className="space-y-4 rounded-b-lg border border-t-0 bg-card px-4 py-3">
              {refused !== null && (
                <Problem text={t('studio.result.failed')} detail={refused}>
                  <Button variant="outline" onClick={generate} disabled={!!why || isPending}>
                    {t('studio.result.tryAgain')}
                  </Button>
                </Problem>
              )}
              {(refused === null || shown) && (
                <Result onAgain={generate} blocked={!!why || isPending} />
              )}
            </div>
          </section>

          {/* what the next Generate uses, then what changes the sound already there */}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
            <label className="flex items-center gap-2 text-sm">
              {t('gameLines.takes')}
              <select
                value={takeCount}
                onChange={(e) => setTakeCount(Number(e.target.value))}
                className="h-10 rounded-md border border-input bg-card px-2 text-sm font-semibold"
              >
                {[1, 2, 3].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </label>
            <FormItem className="flex min-w-0 items-center gap-2 space-y-0 text-sm [&_button_[data-licence]]:hidden">
              <span className="shrink-0">{t('gameLines.model')}</span>
              <EngineModelSelector selectedProfile={profile} />
            </FormItem>
            <ModelInstead model={model} className="w-full" />
          </div>
          <LargeModelNote large={model.name.endsWith('1.7B')} />
          <LeavesPc engine={model.engine} />
          <TimbrePanel
            chain={chain}
            onChange={(next) => !sameChain(next, chain) && retune({ chain: next })}
            voice={voice?.name ?? t('studio.timbre.theVoice')}
            actions={
              <>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!past.length}
                  onClick={undo}
                  aria-keyshortcuts="Control+Z"
                >
                  <Undo2 />
                  {t('studio.undo')}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!future.length}
                  onClick={redo}
                  aria-keyshortcuts="Control+Y"
                >
                  <Redo2 />
                  {t('studio.redo')}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={sameChain(chain, [])}
                  onClick={() => retune({ chain: [] })}
                >
                  {t('studio.timbre.reset')}
                </Button>
              </>
            }
          />
          <Button
            variant="outline"
            disabled={!voice || saved || saveForVoice.isPending}
            onClick={() => saveForVoice.mutate()}
          >
            {t(saved && !sameChain(chain, []) ? 'studio.timbre.saved' : 'studio.timbre.save', {
              voice: voice?.name ?? t('studio.timbre.theVoice'),
            })}
          </Button>
        </div>

        <Tabs
          value={side}
          onValueChange={setSide}
          className="col-span-2 flex max-h-[640px] min-h-0 flex-col rounded-lg border bg-card p-4 min-[1080px]:col-span-1 min-[1080px]:max-h-none"
        >
          <TabsList className="mb-3 grid h-auto shrink-0 grid-cols-2 bg-transparent p-0">
            {['examples', 'sounds'].map((name) => (
              <TabsTrigger
                key={name}
                value={name}
                className="h-10 rounded-none border-b-2 border-border text-xs font-extrabold uppercase tracking-wide text-muted-foreground data-[state=active]:border-accent data-[state=active]:text-accent data-[state=active]:bg-transparent data-[state=active]:shadow-none"
              >
                {t(`studio.${name}.title`)}
              </TabsTrigger>
            ))}
          </TabsList>
          <TabsContent
            value="examples"
            className="mt-0 flex min-h-0 flex-1 flex-col data-[state=inactive]:hidden"
          >
            <ExampleLines
              tones={voice?.tones ?? {}}
              player={player}
              chain={chosenChain}
              blocked={!!cannotSpeak}
              voice={voice?.name ?? ''}
              onUse={(line, asked) => {
                setText(line);
                const target = voice?.tones[asked];
                if (target && target.id !== selectedId)
                  retune({ profileId: target.id, chain: chosenChain });
                show(null);
                textBox.current?.focus();
              }}
            />
          </TabsContent>
          <TabsContent
            value="sounds"
            className="mt-0 flex min-h-0 flex-1 flex-col gap-3 data-[state=inactive]:hidden"
          >
            <Sounds onOpen={openSound} />
          </TabsContent>
        </Tabs>
      </div>
      <ProfileForm />
      <ImportVoice open={importing} onClose={() => setImporting(false)} />
    </Form>
  );
}

/** A voice file made by this application, and the yes of the person whose voice it is. */
function ImportVoice({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation();
  const importProfile = useImportProfile();
  const change = useStudioStore((s) => s.change);
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const wrong = !!file && !file.name.endsWith('.voicebox.zip');
  const close = () => {
    setFile(null);
    setConsent(false);
    importProfile.reset();
    onClose();
  };
  return (
    <Dialog open={open} onOpenChange={(next) => !next && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t('studio.import.title')}</DialogTitle>
          <DialogDescription>{t('studio.import.help')}</DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="outline" onClick={() => input.current?.click()}>
            {t(file ? 'studio.import.other' : 'studio.import.choose')}
          </Button>
          <span className="min-w-0 break-all">{file?.name}</span>
          <input
            ref={input}
            type="file"
            accept=".voicebox.zip,.zip"
            className="hidden"
            onChange={(e) => {
              importProfile.reset();
              setFile(e.target.files?.[0] ?? null);
              setConsent(false);
              e.target.value = '';
            }}
          />
        </div>
        <label className="flex items-center gap-2" htmlFor="import-consent">
          <Checkbox id="import-consent" checked={consent} onCheckedChange={setConsent} />
          {t('profileForm.consent')}
        </label>
        {(wrong || importProfile.isError) && (
          <p role="alert" className="text-destructive">
            {wrong
              ? t('main.import.invalidDescription')
              : `${t('main.import.failedTitle')}. ${importProfile.error?.message}`}{' '}
            {!wrong && <DebugButton error={importProfile.error?.message} />}
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={close}>
            {t('common.cancel')}
          </Button>
          <Button
            disabled={!file || wrong || !consent || importProfile.isPending}
            onClick={() =>
              file &&
              importProfile.mutate(file, {
                onSuccess: (made) => {
                  change({ profileId: made.id, chain: null });
                  close();
                },
              })
            }
          >
            {t(importProfile.isPending ? 'main.import.importing' : 'main.import.action')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
