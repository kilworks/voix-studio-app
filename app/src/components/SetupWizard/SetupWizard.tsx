import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, Loader2 } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { TitleBarDragRegion } from '@/components/TitleBarDragRegion';
import { Button } from '@/components/ui/button';
import { apiClient } from '@/lib/api/client';
import type { SetupCheck, SetupTier, SetupTierId, VoiceProfileResponse } from '@/lib/api/types';
import { useCardRestart, useGpuSetup } from '@/lib/hooks/useGpuSetup';
import { useStarterVoices } from '@/lib/hooks/useProfiles';
import { TOP_SAFE_AREA_PADDING } from '@/lib/constants/ui';
import { RoundLogo } from '@/components/RoundLogo';
import { cn } from '@/lib/utils/cn';
import { useSetupStore } from '@/stores/setupStore';
import type { ModelSize } from '@/lib/voiceModel';
import { useUIStore } from '@/stores/uiStore';
import { CheckStep } from './CheckStep';
import { formatMegabytes } from './format';
import { PrivacyStep } from './PrivacyStep';
import { CardProgress, StarterProgress, StarterStep } from './StarterStep';
import { TryStep, type WelcomeResult } from './TryStep';
import { useStarterDownload } from './useStarterDownload';
import { VoiceStep } from './VoiceStep';

type Step = 'get' | 'voice' | 'try';

// The voices are English, whatever the language of the PC
const FIRST_LINE = 'Hello! I was made on this computer.';

const CHECK_QUERY_KEY = ['setup', 'check'];

/**
 * Full-window first-run setup: get what this PC needs → choose a voice → type, listen, save.
 * Every step can be skipped; finishing or skipping records the outcome so the
 * wizard does not open on the next launch.
 */
export function SetupWizard() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const closeSetup = useSetupStore((s) => s.closeSetup);
  const setSelectedProfileId = useUIStore((s) => s.setSelectedProfileId);
  const pickModel = useUIStore((s) => s.pickModel);
  const [stepIndex, setStepIndex] = useState(0);
  const [visited, setVisited] = useState(0);
  const [selectedTier, setSelectedTier] = useState<SetupTierId | null>(null);
  const [tierTouched, setTierTouched] = useState(false);
  const [voice, setVoice] = useState<VoiceProfileResponse | null>(null);
  const [text, setText] = useState(FIRST_LINE);
  const [welcome, setWelcome] = useState<WelcomeResult | null>(null);
  const [leaving, setLeaving] = useState(false);
  const [withCard, setWithCard] = useState(true);
  // The one button was pressed with the graphics card chosen: its engine comes after the voices
  const [cardAsked, setCardAsked] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const refreshNext = useRef(false);
  const { state: download, start, cancel } = useStarterDownload();

  // Once a download starts, the selection is the user's: a later re-check
  // (for example a GPU self-test finishing) must not swap the tier under it.
  const startDownload = useCallback(
    (target: SetupTier) => {
      setTierTouched(true);
      void start(target);
    },
    [start],
  );

  // The included voices load in the background: what is advised depends on them
  const included = useStarterVoices();
  const checkQuery = useQuery<SetupCheck, Error>({
    queryKey: [...CHECK_QUERY_KEY, included.data],
    enabled: !included.isPending,
    placeholderData: keepPreviousData,
    queryFn: () => {
      const refresh = refreshNext.current;
      refreshNext.current = false;
      return apiClient.getSetupCheck(refresh);
    },
    staleTime: Number.POSITIVE_INFINITY,
    refetchOnWindowFocus: false,
    retry: 1,
    refetchInterval: (query) =>
      query.state.data?.probes.some(
        (p) => p.id === 'accelerator' && p.detail.self_test_status === 'pending',
      )
        ? 3000
        : false,
  });
  const check = checkQuery.data;

  useEffect(() => {
    if (!check || tierTouched) return;
    setSelectedTier(check.recommended_tier);
  }, [check, tierTouched]);

  const tier = check?.tiers.find((x) => x.id === selectedTier) ?? null;
  const tierReady =
    !!tier && (tier.ready || (download.phase === 'done' && download.tierId === tier.id));

  const gpu = useGpuSetup().data;
  const engine = gpu?.nvidia && gpu.card_usable && !gpu.active ? gpu.engine : null;
  const engineWorking = ['download', 'check', 'unpack', 'try'].includes(engine?.stage ?? '');
  const engineMb =
    engine && !engine.installed
      ? engine.stopped // complete, it is only tried again
        ? 0
        : Math.max(0, engine.size - engine.partial) / 1e6
      : null;
  const wantCard = engineMb !== null && withCard && selectedTier === check?.recommended_tier;
  const cardLeft = wantCard && !cardAsked && !engineWorking;
  const showCard =
    tierReady && !!engine && (cardAsked || engineWorking || engine.stage === 'failed' || engine.stage === 'ready');
  const restart = useCardRestart(!tierReady || speaking);

  const startAll = (target: SetupTier) => {
    if (wantCard) setCardAsked(true);
    if (!tierReady) startDownload(target);
  };

  // A ready-made voice has no other to choose from
  const steps: Step[] = tier && tier.id !== 'included' ? ['get', 'try'] : ['get', 'voice', 'try'];
  const step = steps[Math.min(stepIndex, steps.length - 1)];

  const goTo = useCallback((index: number) => {
    setStepIndex(index);
    setVisited((v) => Math.max(v, index));
  }, []);

  // Once the starter finishes downloading, refresh tier state and move on.
  const lastPhase = useRef(download.phase);
  useEffect(() => {
    if (lastPhase.current !== 'done' && download.phase === 'done') {
      void queryClient.invalidateQueries({ queryKey: CHECK_QUERY_KEY });
      if (stepIndex === 0) goTo(1);
    }
    lastPhase.current = download.phase;
  }, [download.phase, stepIndex, goTo, queryClient]);

  // The window was closed or reloaded during the download: follow it again
  const looked = useRef(false);
  useEffect(() => {
    if (!tier || tierReady || looked.current) return;
    looked.current = true;
    apiClient
      .getActiveTasks()
      .then(({ downloads }) => {
        const names = tier.models.map((model) => model.model_name);
        if (downloads.some((d) => d.status === 'downloading' && names.includes(d.model_name)))
          startDownload(tier);
      })
      .catch(() => {});
  }, [tier, tierReady, startDownload]);

  const leave = useCallback(
    async (skipped: boolean) => {
      setLeaving(true);
      const profileId = voice?.id ?? welcome?.profileId;
      try {
        await apiClient.completeSetup({
          skipped,
          ...(selectedTier && !skipped ? { starter_tier: selectedTier } : {}),
          ...(profileId && !skipped ? { starter_profile_id: profileId } : {}),
        });
      } catch {
        // Leaving must always work; the wizard can be reopened from Settings.
      }
      if (profileId && tier) setSelectedProfileId(profileId);
      // an included voice follows the model that is on the PC, unless its file advises another engine
      if (profileId && tier && (!voice || (voice.own_engine && voice.own_engine !== tier.voice.engine)))
        pickModel({
          voiceId: profileId,
          engine: tier.voice.engine,
          size: (tier.voice.model_size ?? undefined) as ModelSize | undefined,
        });
      await queryClient.invalidateQueries();
      closeSetup();
    },
    [
      selectedTier,
      tier,
      voice,
      welcome,
      setSelectedProfileId,
      pickModel,
      queryClient,
      closeSetup,
    ],
  );

  const recheck = () => {
    refreshNext.current = true;
    void checkQuery.refetch();
  };

  const blocked = !!check?.probes.some((probe) => probe.status === 'error');
  let primary: { label: string; onClick: () => void } | null = null;
  if (step === 'get' && checkQuery.isFetching) {
    primary = null; // the page says that it is looking at the PC
  } else if (step === 'get' && (!tier || blocked || (tier.disabled_reason && !tierReady))) {
    primary = { label: t('setup.actions.recheck'), onClick: recheck };
  } else if (step === 'get' && tier && (!tierReady || cardLeft) && download.phase !== 'downloading') {
    primary = {
      label:
        download.phase === 'error'
          ? t('setup.actions.resume')
          : t('setup.actions.download', {
              size: formatMegabytes(
                (tierReady ? 0 : tier.remaining_mb) + (wantCard ? (engineMb ?? 0) : 0),
              ),
            }),
      onClick: () => startAll(tier),
    };
  } else if (step === 'get' || (step === 'voice' && voice)) {
    primary = { label: t('setup.actions.continue'), onClick: () => goTo(stepIndex + 1) };
  }

  return (
    <div
      className={cn('h-screen flex flex-col overflow-hidden', TOP_SAFE_AREA_PADDING)}
    >
      <TitleBarDragRegion />
      <div className="flex flex-1 min-h-0">
        <aside className="w-64 shrink-0 border-r border-border bg-sidebar px-6 py-8 flex flex-col gap-8">
          <div className="flex items-center gap-3">
            <RoundLogo className="h-11 w-11 text-sm" />
            <span className="font-display text-sm text-white">{t('setup.title')}</span>
          </div>
          <ol className="space-y-1" aria-label={t('setup.title')}>
            {steps.map((id, index) => {
              const active = index === stepIndex;
              const done = index < stepIndex;
              const reachable = index <= visited;
              // a step to come is a name, not a greyed button
              const Row = reachable ? 'button' : 'div';
              return (
                <li key={id}>
                  <Row
                    {...(reachable && { type: 'button', onClick: () => goTo(index) })}
                    aria-current={active ? 'step' : undefined}
                    className={cn(
                      'flex w-full items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors',
                      active
                        ? 'border border-transparent bg-accent font-bold text-accent-foreground'
                        : 'border border-transparent text-muted-foreground',
                      reachable && !active && 'hover:bg-muted/50',
                    )}
                  >
                    <span
                      className={cn(
                        'flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs tabular-nums',
                        active && 'border-accent-foreground',
                        done && 'border-accent bg-accent text-accent-foreground',
                        !active && !done && 'border-border',
                      )}
                    >
                      {done ? <Check className="h-3.5 w-3.5" /> : index + 1}
                    </span>
                    {t(`setup.steps.${id}`)}
                  </Row>
                </li>
              );
            })}
          </ol>
          <p className="mt-auto text-xs leading-relaxed text-muted-foreground">
            {t('setup.subtitle')}
          </p>
        </aside>

        <main className="mx-3 mb-3 flex min-w-0 flex-1 flex-col rounded-xl border border-accent/50 bg-background shadow-[0_0_14px_hsl(var(--accent)/0.2)]">
          <div className="flex-1 overflow-y-auto">
            <div className="mx-auto max-w-2xl px-10 py-10 space-y-6">
              <header className="space-y-1">
                <p className="text-sm text-muted-foreground">
                  {t('setup.stepOf', { current: stepIndex + 1, total: steps.length })}
                </p>
                <h1 className="text-2xl">{t(`setup.${step}.title`)}</h1>
                <p className="text-sm text-muted-foreground">{t(`setup.${step}.description`)}</p>
              </header>

              {step === 'get' && !check && !checkQuery.error && (
                <p role="status" className="flex items-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {t('setup.check.running')}
                </p>
              )}
              {step === 'get' && check && (
                <StarterStep
                  check={check}
                  selected={selectedTier}
                  onSelect={(id) => {
                    setTierTouched(true);
                    setSelectedTier(id);
                  }}
                  download={download}
                  engineMb={cardAsked || engineWorking || engine?.stage ? null : engineMb}
                  withCard={withCard}
                  onCard={setWithCard}
                />
              )}
              {step === 'voice' && (
                <VoiceStep
                  chosen={voice}
                  onChoose={(chosen) => {
                    setVoice(chosen);
                    goTo(stepIndex + 1);
                  }}
                  onReadyMade={() => {
                    setTierTouched(true);
                    setSelectedTier('light');
                    goTo(0);
                  }}
                />
              )}
              {step === 'try' && tier && (
                <TryStep
                  tier={tier}
                  ready={tierReady && restart.status !== 'restarting'}
                  onSpeaking={setSpeaking}
                  voice={tier.id === 'included' ? voice : null}
                  text={text}
                  onText={setText}
                  result={welcome}
                  onResult={setWelcome}
                  onFinish={() => void leave(false)}
                />
              )}
              {/* on the first step, starting it is the main button */}
              {tier && !tierReady && (step !== 'get' || download.phase !== 'idle') && (
                <StarterProgress
                  tier={tier}
                  download={download}
                  onStart={step === 'get' ? undefined : () => startAll(tier)}
                  onCancel={() => {
                    setCardAsked(false);
                    void cancel();
                  }}
                  after={cardAsked ? engineMb : null}
                />
              )}
              {showCard && engine && (
                <CardProgress engine={engine} start={cardAsked} restart={restart} />
              )}
              {cardAsked && gpu?.active && (
                <p role="status" className="font-bold">
                  {t('setup.card.active')}
                </p>
              )}
              {step === 'get' && (check || checkQuery.error) && (
                <details open={blocked || !!checkQuery.error}>
                  <summary className="cursor-pointer rounded-md py-1 font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                    {t('setup.get.more')}
                  </summary>
                  <div className="mt-2 space-y-6">
                    <CheckStep
                      check={check}
                      isFetching={checkQuery.isFetching && !check}
                      error={checkQuery.error}
                    />
                    <PrivacyStep />
                  </div>
                </details>
              )}
            </div>
          </div>

          <footer className="flex items-center gap-2 border-t border-border/60 px-10 py-4">
            {/* once a sound is made nothing is skipped any more; once saved, the main button says it */}
            {!welcome?.saved && (
              <Button variant="ghost" onClick={() => void leave(!welcome)} disabled={leaving}>
                {t(welcome ? 'setup.actions.finish' : 'setup.actions.skip')}
              </Button>
            )}
            <div className="ml-auto flex items-center gap-2">
              {stepIndex > 0 && (
                <Button variant="outline" onClick={() => goTo(stepIndex - 1)} disabled={leaving}>
                  {t('setup.actions.back')}
                </Button>
              )}
              {primary && (
                <Button size="lg" onClick={primary.onClick} disabled={leaving}>
                  {primary.label}
                </Button>
              )}
              {step === 'voice' && !voice && <p className="font-bold">{t('setup.voice.why')}</p>}
            </div>
          </footer>
        </main>
      </div>
    </div>
  );
}
