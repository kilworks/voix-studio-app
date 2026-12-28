import { describe, expect, test } from 'bun:test';
import type { EffectConfig } from '@/lib/api/types';
import { isFar, sameChain, sliderValues, withSlider } from './timbre';

const radio: EffectConfig = { type: 'highpass', enabled: true, params: { cutoff_frequency_hz: 300 } };

describe('timbre', () => {
  test('a slider changes its own value and keeps the others and the filters', () => {
    const chain = withSlider(withSlider([radio], 'pitch', -2), 'speed', 1.2);
    expect(sliderValues(chain)).toEqual({ pitch: -2, depth: 0, speed: 1.2, brightness: 0 });
    expect(chain[1]).toEqual(radio);
    expect(chain).toHaveLength(2);
  });
  test('every slider back in the middle is the natural voice, with no effect left', () => {
    expect(withSlider(withSlider([], 'depth', -3), 'depth', 0)).toEqual([]);
  });
  test('the given chain is not modified', () => {
    const chain = withSlider([], 'pitch', 1);
    withSlider(chain, 'pitch', 5);
    expect(sliderValues(chain).pitch).toBe(1);
  });
  test('two chains are the same when they sound the same', () => {
    expect(sameChain(null, [])).toBe(true);
    expect(sameChain([{ ...radio, enabled: false }], undefined)).toBe(true);
    expect(sameChain(withSlider([], 'pitch', 0), [])).toBe(true);
    // the server returns the parameters in its own order
    const pitch = { type: 'timbre', enabled: true, params: { speed: 1, brightness: 0, depth: 0, pitch: 2 } };
    expect(sameChain(withSlider([], 'pitch', 2), [pitch])).toBe(true);
    expect(sameChain(withSlider([], 'pitch', 2), [])).toBe(false);
  });
  test('far from the person: large moves or a filter, not a small touch', () => {
    expect(isFar(withSlider([], 'pitch', -1))).toBe(false);
    expect(isFar(withSlider([], 'speed', 1.4))).toBe(false);
    expect(isFar(withSlider([], 'depth', 3))).toBe(true);
    expect(isFar([radio])).toBe(true);
  });
});
