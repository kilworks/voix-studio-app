import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Slider } from '@/components/ui/slider';
import { apiClient } from '@/lib/api/client';
import type { EffectConfig } from '@/lib/api/types';
import { useTimbrePresets } from '@/lib/hooks/useTimbreName';
import {
  hasEffect,
  isFar,
  NEUTRAL,
  SLIDER_NAMES,
  type SliderName,
  sameChain,
  sliderValues,
  withSlider,
} from '@/lib/timbre';
import { cn } from '@/lib/utils/cn';

/** Presets and four sliders. Used for a sound in the studio and for a voice in the game lines. */
export function TimbrePanel({
  chain,
  onChange,
  voice,
  actions,
}: {
  chain: EffectConfig[];
  /** Called once per choice: when a slider is let go, not while it moves. */
  onChange: (chain: EffectConfig[]) => void;
  voice: string;
  actions?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const [moving, setMoving] = useState<EffectConfig[] | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new timbre from outside (undo, preset) ends the move
  useEffect(() => setMoving(null), [chain]);
  const shown = moving ?? chain;
  const values = sliderValues(shown);

  const choices = useTimbrePresets();
  const { data: effects } = useQuery({
    queryKey: ['availableEffects'],
    queryFn: () => apiClient.getAvailableEffects(),
    staleTime: Number.POSITIVE_INFINITY,
  });
  const ranges = effects?.effects.find((e) => e.type === 'timbre')?.params;

  const written = (name: SliderName, value: number) =>
    name === 'speed'
      ? `${value.toFixed(2)}×`
      : `${value > 0 ? '+' : ''}${value}${name === 'brightness' ? ' dB' : ''}`;

  return (
    <section aria-labelledby="timbre-title" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="timbre-title" className="mr-auto text-xs font-extrabold uppercase tracking-widest text-accent">
          {t('studio.timbre.title')}
        </h2>
        {actions}
      </div>

      <div role="group" aria-label={t('studio.timbre.presets')} className="flex flex-wrap gap-2">
        {choices.map((preset) => {
          const pressed = sameChain(preset.effects_chain, shown);
          return (
            <button
              key={preset.name}
              type="button"
              aria-pressed={pressed}
              onClick={() => onChange(preset.effects_chain)}
              className={cn(
                'h-10 rounded-md border px-3 text-xs font-extrabold uppercase tracking-wide transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 ring-offset-background',
                pressed
                  ? 'border-accent bg-accent text-accent-foreground'
                  : 'border-input hover:border-accent hover:bg-foreground/10',
              )}
            >
              {t(`studio.timbre.preset.${preset.name}`)}
            </button>
          );
        })}
      </div>

      {ranges && (
        <div className="grid grid-cols-[repeat(auto-fit,minmax(max(200px,calc(50%_-_12px)),1fr))] gap-x-6 gap-y-1">
          {SLIDER_NAMES.map((name) => (
            <div key={name}>
              <div className="flex items-baseline justify-between gap-2">
                <span id={`timbre-${name}`} className="text-sm font-bold">{t(`studio.timbre.slider.${name}.name`)}</span>
                <span className="text-sm tabular-nums">{written(name, values[name])}</span>
              </div>
              <div className="flex items-center gap-4 text-sm text-muted-foreground">
                <span aria-hidden>{t(`studio.timbre.slider.${name}.low`)}</span>
                <Slider
                  className="h-7 min-w-0 flex-1"
                  aria-labelledby={`timbre-${name}`}
                  aria-valuetext={written(name, values[name])}
                  min={ranges[name].min}
                  max={ranges[name].max}
                  step={ranges[name].step}
                  origin={NEUTRAL[name]}
                  value={[values[name]]}
                  onValueChange={([value]) => setMoving(withSlider(shown, name, value))}
                  onValueCommit={([value]) => onChange(withSlider(shown, name, value))}
                />
                <span aria-hidden>{t(`studio.timbre.slider.${name}.high`)}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      <p
        className={cn('text-sm', isFar(shown) ? 'text-foreground' : 'text-muted-foreground')}
        aria-live="polite"
      >
        {t(
          hasEffect(shown)
            ? 'studio.timbre.effect'
            : isFar(shown)
              ? 'studio.timbre.far'
              : 'studio.timbre.near',
          { voice },
        )}
      </p>
    </section>
  );
}
