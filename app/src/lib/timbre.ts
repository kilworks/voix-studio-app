/** The timbre of a voice is an effects chain: one « timbre » effect for the sliders, then filters from a preset. */
import type { EffectConfig } from '@/lib/api/types';

export const NEUTRAL = { pitch: 0, depth: 0, speed: 1, brightness: 0 };
export type SliderName = keyof typeof NEUTRAL;
export const SLIDER_NAMES = Object.keys(NEUTRAL) as SliderName[];

/** The presets offered as buttons, by the name the server gives them. Natural is the empty chain. */
export const PRESET_NAMES = ['Deeper', 'Brighter', 'Radio', 'Phone'];

type Chain = EffectConfig[] | null | undefined;

export function sliderValues(chain: Chain): Record<SliderName, number> {
  return { ...NEUTRAL, ...chain?.find((e) => e.type === 'timbre' && e.enabled)?.params };
}

export function withSlider(chain: Chain, name: SliderName, value: number): EffectConfig[] {
  const params = { ...sliderValues(chain), [name]: value };
  const filters = (chain ?? []).filter((e) => e.type !== 'timbre');
  return SLIDER_NAMES.every((n) => params[n] === NEUTRAL[n])
    ? filters
    : [{ type: 'timbre', enabled: true, params }, ...filters];
}

/** What is heard, written the same way whatever the order of the parameters. */
function heard(chain: Chain): string {
  return JSON.stringify(
    (chain ?? [])
      .filter(
        (e) =>
          e.enabled &&
          !(
            e.type === 'timbre' &&
            SLIDER_NAMES.every((n) => (e.params[n] ?? NEUTRAL[n]) === NEUTRAL[n])
          ),
      )
      .map((e) => [e.type, Object.entries(e.params).sort(([a], [b]) => (a < b ? -1 : 1))]),
  );
}

export const sameChain = (a: Chain, b: Chain) => heard(a) === heard(b);

/** Radio, Phone: something the four sliders do not show. */
export const hasEffect = (chain: Chain) =>
  (chain ?? []).some((e) => e.type !== 'timbre' && e.enabled);

/** Changed enough that people may no longer recognise the person. Speed alone does not hide a voice. */
export function isFar(chain: Chain): boolean {
  const { pitch, depth, brightness } = sliderValues(chain);
  return (
    Math.abs(pitch) >= 3 || Math.abs(depth) >= 2 || Math.abs(brightness) >= 7 || hasEffect(chain)
  );
}
