import { Download, Play } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AudioBars } from '@/components/AudioBars';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { apiClient } from '@/lib/api/client';
import type { SetupTier, VoiceProfileResponse } from '@/lib/api/types';
import { usePlatform } from '@/platform/PlatformContext';

export interface WelcomeResult {
  tierId: SetupTier['id'];
  profileId: string;
  generationId: string;
  text: string;
  saved: boolean;
}

interface TryStepProps {
  tier: SetupTier;
  /** What is needed is on the PC. */
  ready: boolean;
  /** The included voice chosen before, or null: the ready-made voice of the tier. */
  voice: VoiceProfileResponse | null;
  text: string;
  onText: (text: string) => void;
  /** The last sound made in this setup: going Back and returning does not make it again. */
  result: WelcomeResult | null;
  onResult: (result: WelcomeResult) => void;
  onFinish: () => void;
  /** A sound is being made: the server must not restart now. */
  onSpeaking: (speaking: boolean) => void;
}

function waitForGeneration(generationId: string, sources: Set<EventSource>): Promise<void> {
  return new Promise((resolve, reject) => {
    const source = new EventSource(apiClient.getGenerationStatusUrl(generationId));
    sources.add(source);
    const finish = () => {
      source.close();
      sources.delete(source);
    };
    source.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data) as { status: string; error?: string | null };
        if (data.status === 'completed') {
          finish();
          resolve();
        } else if (data.status === 'failed' || data.status === 'not_found') {
          finish();
          reject(new Error(data.error || data.status));
        }
      } catch {
        // Ignore malformed events.
      }
    };
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) {
        finish();
        reject(new Error('Lost connection to Voix Studio'));
      }
    };
  });
}

/** Type, listen, save: the main button is always the next thing to do. */
export function TryStep({
  tier,
  ready,
  voice,
  text,
  onText,
  result,
  onResult,
  onFinish,
  onSpeaking,
}: TryStepProps) {
  const { t } = useTranslation();
  const { filesystem } = usePlatform();
  // « wanted »: Listen was pressed before the end of the download
  const [phase, setPhase] = useState<'idle' | 'wanted' | 'speaking' | 'saving'>('idle');
  const [hint, setHint] = useState('');
  const [error, setError] = useState('');
  const [playing, setPlaying] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const alive = useRef(true);
  const sources = useRef(new Set<EventSource>());

  const line = text.trim();
  const made =
    result &&
    result.tierId === tier.id &&
    result.text === line &&
    (!voice || voice.id === result.profileId)
      ? result
      : null;

  useEffect(() => {
    alive.current = true;
    const open = sources.current;
    return () => {
      alive.current = false;
      for (const source of open) source.close();
      open.clear();
      audio.current?.pause();
    };
  }, []);

  const play = useCallback((generationId: string) => {
    audio.current?.pause();
    const sound = new Audio(apiClient.getAudioUrl(generationId));
    audio.current = sound;
    sound.onplay = () => setPlaying(true);
    sound.onended = () => setPlaying(false);
    sound.onpause = () => setPlaying(false);
    sound.play().catch(() => setPlaying(false));
  }, []);

  const speak = useCallback(async () => {
    setPhase('speaking');
    setError('');
    try {
      const profileId = voice?.id ?? (await apiClient.createStarterProfile(tier.id)).id;
      const generation = await apiClient.generateSpeech({
        profile_id: profileId,
        text: line,
        language: tier.voice.language,
        engine: tier.voice.engine,
        ...(tier.voice.model_size ? { model_size: tier.voice.model_size } : {}),
      });
      if (!alive.current) return;
      if (generation.status !== 'completed') await waitForGeneration(generation.id, sources.current);
      if (!alive.current) return;
      onResult({ tierId: tier.id, profileId, generationId: generation.id, text: line, saved: false });
      play(generation.id);
    } catch (e) {
      if (alive.current) setError(e instanceof Error ? e.message : String(e));
    }
    if (alive.current) setPhase('idle');
  }, [tier, voice, line, onResult, play]);

  useEffect(() => {
    if (phase === 'wanted' && ready) void speak();
  }, [phase, ready, speak]);

  useEffect(() => {
    onSpeaking(phase === 'speaking');
    return () => onSpeaking(false);
  }, [phase, onSpeaking]);

  const listen = () => {
    setHint(line ? '' : t('setup.try.empty'));
    if (line) setPhase('wanted');
    else box.current?.focus();
  };

  const save = async (sound: WelcomeResult) => {
    setPhase('saving');
    setError('');
    try {
      const blob = await apiClient.exportGenerationAudio(sound.generationId, 'wav');
      const place = await filesystem.saveFile('my-first-sound.wav', blob, [
        { name: 'Audio File', extensions: ['wav'] },
      ]);
      if (place !== null) onResult({ ...sound, saved: true }); // null: the person closed the window
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    if (alive.current) setPhase('idle');
  };

  const status =
    phase === 'wanted'
      ? t('setup.try.waitingDownload')
      : phase === 'speaking'
        ? t('setup.try.generating')
        : hint || (made?.saved ? t('setup.try.saved') : made ? t('setup.try.done') : '');

  return (
    <div className="space-y-4">
      <div className="grid gap-2">
        <Label htmlFor="first-line">
          {voice ? t('setup.try.line', { name: voice.name }) : t('setup.try.lineReadyMade')}
        </Label>
        <Textarea
          id="first-line"
          ref={box}
          rows={3}
          maxLength={300}
          value={text}
          readOnly={phase !== 'idle'}
          onChange={(event) => {
            setHint('');
            onText(event.target.value);
          }}
        />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {phase !== 'idle' ? null : made?.saved ? (
          <Button size="lg" onClick={onFinish}>
            {t('setup.actions.finish')}
          </Button>
        ) : made ? (
          <Button size="lg" onClick={() => void save(made)}>
            <Download />
            {t('setup.try.save')}
          </Button>
        ) : (
          <Button size="lg" onClick={listen}>
            <Play />
            {t('setup.try.listen')}
          </Button>
        )}
        {made && phase === 'idle' && (
          <Button size="lg" variant="outline" onClick={() => play(made.generationId)}>
            <Play />
            {t('setup.try.play')}
          </Button>
        )}
        <div className="h-6 w-16 text-accent">
          <AudioBars mode={phase === 'speaking' ? 'generating' : playing ? 'playing' : 'idle'} />
        </div>
      </div>
      <p role="status" className="min-h-6 font-bold">
        {status}
      </p>
      {error && (
        <p role="alert" className="flex flex-wrap items-center gap-3 text-sm">
          <span className="min-w-0 break-words">{t('setup.try.failed', { error })}</span>
          <DebugButton error={error} />
        </p>
      )}
    </div>
  );
}
