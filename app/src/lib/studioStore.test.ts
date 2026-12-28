import { beforeEach, expect, test } from 'bun:test';
import type { EffectConfig, HistoryResponse } from '@/lib/api/types';
import { versionWith } from '@/lib/listen';
import { sameChain } from '@/lib/timbre';
import { useStudioStore } from '@/stores/studioStore';
import { useUIStore } from '@/stores/uiStore';

console.warn = () => {}; // no browser storage here, said at each change

const effect = (pitch: number): EffectConfig[] => [
  { type: 'timbre', enabled: true, params: { pitch } },
];
const studio = () => useStudioStore.getState();
const kept: Record<string, EffectConfig[]> = { keeper: [], calm: effect(-2), miller: effect(3) };
const chosen = () => useUIStore.getState().selectedProfileId ?? 'keeper';

/** What Result.tsx applies to the sound shown, if anything. */
const applied = (profileId: string) =>
  studio().asked?.profileId === profileId ? studio().asked?.chain : undefined;

beforeEach(() => {
  useUIStore.setState({ selectedProfileId: 'keeper' });
  useStudioStore.setState({
    chain: null,
    asked: null,
    past: [],
    future: [],
    takes: [],
    shown: null,
  });
});

test('a sound shown takes neither the voice nor the timbre chosen on another screen', () => {
  studio().change({ chain: effect(1) }, kept.keeper);
  studio().setTakes(['sound of keeper']);
  useUIStore.getState().setSelectedProfileId('miller'); // the box of Stories does that
  expect(studio().chain).toBeNull();
  expect(applied('keeper')).toBeUndefined();
  studio().change({ chain: effect(4) }, kept.miller);
  expect(applied('keeper')).toBeUndefined();
});

test('the timbre chosen follows the sound of the same voice, and undo gives it back', () => {
  studio().setTakes(['a']);
  studio().change({ chain: effect(1) }, kept.keeper);
  expect(applied('keeper')).toEqual(effect(1));
  studio().undo();
  expect(applied('keeper')).toEqual([]);
  expect(studio().shown).toBe('a');
});

test('another voice starts with no sound, and undo comes back to the voice and its timbre', () => {
  studio().change({ chain: effect(1) }, kept.keeper);
  studio().setTakes(['a']);
  studio().change({ profileId: 'miller', chain: null }, kept.keeper);
  expect([studio().shown, studio().asked]).toEqual([null, null]);
  studio().undo();
  expect([chosen(), studio().chain]).toEqual(['keeper', effect(1)]);
});

test('listening finds the version already made with this timbre, and never one of another take', () => {
  const sound = {
    versions: [
      { id: 'old', is_default: false },
      { id: 'old low', is_default: false, effects_chain: effect(-2), source_version_id: 'old' },
      { id: 'new', is_default: false },
      { id: 'new high', is_default: true, effects_chain: effect(3), source_version_id: 'new' },
    ],
  } as unknown as HistoryResponse;
  expect(versionWith(sound, effect(3))?.id).toBe('new high');
  expect(versionWith(sound, [])?.id).toBe('new');
  expect(versionWith(sound, effect(-2))).toBeUndefined();
});

test('choices at random: a sound only ever takes a timbre chosen on the studio for its own voice', () => {
  const seed = Math.floor(Math.random() * 1e6);
  let state = seed;
  const dice = (n: number) => {
    state = (state * 1103515245 + 12345) % 2147483648;
    return Math.floor((state / 2147483648) * n);
  };
  const voices = Object.keys(kept);
  // the timbres the person chose for each voice, by hand
  const byHand: Record<string, EffectConfig[][]> = {
    keeper: [[]],
    calm: [kept.calm],
    miller: [kept.miller],
  };
  for (let step = 0; step < 2000; step++) {
    const id = voices[dice(3)];
    const chain = effect(dice(9) - 4);
    const action = dice(6);
    if (action === 0) studio().change({ profileId: id, chain: null }, kept[chosen()]);
    if (action === 1) {
      byHand[chosen()].push(chain);
      studio().change({ chain }, kept[chosen()]);
    }
    if (action === 2) useUIStore.getState().setSelectedProfileId(id);
    if (action === 3) studio().undo();
    if (action === 4) studio().redo();
    if (action === 5) {
      studio().forgetAsked();
      studio().setTakes([`${step}`]);
    }
    const asked = studio().asked;
    if (!asked) continue;
    const note = `seed ${seed}, step ${step}`;
    expect(asked.profileId, note).toBe(chosen());
    expect(
      byHand[asked.profileId as string].some((c) => sameChain(c, asked.chain)),
      note,
    ).toBe(true);
  }
});
