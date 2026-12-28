import { expect, test } from 'bun:test';
import type { CapabilityReadiness, ModelStatus, VoiceProfileResponse } from '@/lib/api/types';
import { dotClass, needsAttention } from '@/lib/readiness';
import { chooseLineModel, chooseModel, type Known, type ModelSize, type PickedModel } from '@/lib/voiceModel';
import cases from '@/lib/voiceModelCases.json';

test('a voice brings the model it was checked with, whatever was picked for another voice', () => {
  // the same table as backend/tests/test_right_voice.py
  for (const row of cases as (VoiceProfileResponse & { preset?: string; model_size: string })[]) {
    const voice = row.preset ? { ...row, voice_type: 'preset', preset_engine: row.preset } : row;
    const { engine, size } = chooseModel({
      voiceId: 'here',
      voice: voice as VoiceProfileResponse,
      picked: { voiceId: 'another', engine: 'qwen', size: '1.7B' },
    });
    expect([engine, size ?? null]).toEqual([row.engine, row.model_size] as never);
  }
});

const ORDERS = (function all(left: number[]): number[][] {
  return left.length
    ? left.flatMap((n) => all(left.filter((m) => m !== n)).map((rest) => [n, ...rest]))
    : [[]];
})([0, 1, 2, 3]);

const cloned = (own_engine: string | null = null, own_model_size: ModelSize | null = null) =>
  ({ voice_type: 'cloned', own_engine, own_model_size }) as VoiceProfileResponse;
const preset = (engine: string) =>
  ({ voice_type: 'preset', preset_engine: engine, own_engine: engine }) as VoiceProfileResponse;
const onDisk = (...names: string[]) =>
  [
    'qwen-tts-1.7B',
    'qwen-tts-0.6B',
    'qwen-custom-voice-1.7B',
    'qwen-custom-voice-0.6B',
    'chatterbox-turbo',
    'kokoro',
  ].map((model_name) => ({ model_name, downloaded: names.includes(model_name) }) as ModelStatus);
const hand = (
  engine: PickedModel['engine'],
  size?: ModelSize,
  voiceId: string | null = 'v',
): PickedModel => ({ voiceId, engine, size });

// voice, advice for the card, models here, picked by hand -> model used, size advised and absent, size offered
const SITUATIONS: [
  string,
  VoiceProfileResponse,
  ModelSize,
  string[],
  PickedModel | null,
  string,
  ModelSize?,
  ModelSize?,
][] = [
  // the voices of the first start, the application opened again
  ['balanced', preset('qwen_custom_voice'), '1.7B', ['qwen-custom-voice-0.6B'], null, 'qwen-custom-voice-0.6B', '1.7B'],
  ['best', preset('qwen_custom_voice'), '0.6B', ['qwen-custom-voice-1.7B'], null, 'qwen-custom-voice-1.7B', '0.6B'],
  ['light', preset('kokoro'), '1.7B', ['kokoro'], null, 'kokoro'],
  // a voice that advises nothing
  ['only the large one', cloned(), '0.6B', ['qwen-tts-1.7B'], null, 'qwen-tts-1.7B', '0.6B'],
  ['only the small one', cloned(), '1.7B', ['qwen-tts-0.6B'], null, 'qwen-tts-0.6B', '1.7B'],
  ['both', cloned(), '0.6B', ['qwen-tts-1.7B', 'qwen-tts-0.6B'], null, 'qwen-tts-0.6B'],
  ['none', cloned(), '0.6B', [], null, 'qwen-tts-0.6B'],
  ['another engine is not a replacement', cloned(), '0.6B', ['qwen-custom-voice-1.7B', 'kokoro'], null, 'qwen-tts-0.6B'],
  // a voice that advises a model
  ['the voice before the card', cloned('qwen', '0.6B'), '1.7B', ['qwen-tts-0.6B', 'qwen-tts-1.7B'], null, 'qwen-tts-0.6B'],
  ['its size is not here', cloned('qwen', '0.6B'), '0.6B', ['qwen-tts-1.7B'], null, 'qwen-tts-1.7B', '0.6B'],
  ['its engine is not here', cloned('chatterbox_turbo'), '1.7B', ['qwen-tts-1.7B'], null, 'chatterbox-turbo'],
  // picked by hand
  ['by hand, against the voice', cloned('qwen', '0.6B'), '0.6B', ['qwen-tts-0.6B', 'qwen-tts-1.7B'], hand('qwen', '1.7B'), 'qwen-tts-1.7B'],
  ['by hand, against the card', cloned(), '0.6B', ['qwen-tts-0.6B', 'qwen-tts-1.7B'], hand('qwen', '1.7B'), 'qwen-tts-1.7B'],
  ['by hand, not here: offered only', cloned(), '0.6B', ['qwen-tts-0.6B'], hand('qwen', '1.7B'), 'qwen-tts-1.7B', undefined, '0.6B'],
  ['by hand, for a voice of the first start', preset('qwen_custom_voice'), '1.7B', ['qwen-custom-voice-0.6B'], hand('qwen_custom_voice', '1.7B'), 'qwen-custom-voice-1.7B', undefined, '0.6B'],
  ['another engine, by hand', cloned('qwen', '0.6B'), '1.7B', ['chatterbox-turbo'], hand('chatterbox_turbo'), 'chatterbox-turbo'],
  // picked for another voice
  ['the next voice advises its own', cloned('qwen', '0.6B'), '1.7B', ['qwen-tts-0.6B', 'qwen-tts-1.7B'], hand('qwen', '1.7B', 'w'), 'qwen-tts-0.6B'],
  ['the next voice advises nothing', cloned(), '0.6B', ['qwen-tts-0.6B', 'qwen-tts-1.7B'], hand('qwen', '1.7B', 'w'), 'qwen-tts-1.7B'],
  ['the next voice cannot use it', preset('kokoro'), '0.6B', ['kokoro'], hand('qwen', '1.7B', 'w'), 'kokoro'],
];

for (const [name, voice, card, here, picked, used, insteadOf, offer] of SITUATIONS)
  test(`whatever arrives first, the same model: ${name}`, () => {
    expect(ORDERS.length).toBe(24);
    for (const order of ORDERS) {
      const parts: Partial<Known>[] = [{ voice }, { card }, { models: onDisk(...here) }, { picked }];
      let known: Known = { voiceId: 'v' };
      for (const part of order) {
        known = { ...known, ...parts[part] };
        const now = chooseModel(known);
        // from the moment it is picked by hand, nothing replaces it
        if (known.picked?.voiceId === 'v') expect(now.name).toBe(used);
      }
      const { name: last, insteadOf: absent, offer: other } = chooseModel(known);
      expect({ order, last, absent, other }).toEqual({
        order,
        last: used,
        absent: insteadOf,
        other: offer,
      });
    }
  });

test('a card too small for 1.7B gets it from the hand only, whatever arrives first', () => {
  const both = ['qwen-tts-0.6B', 'qwen-tts-1.7B'];
  const advising = cloned('qwen', '1.7B');
  const large = hand('qwen', '1.7B');
  for (const [voice, here, picked, used, offer] of [
    [advising, both, null, 'qwen-tts-0.6B'],
    [advising, both, large, 'qwen-tts-1.7B'],
    // 0.6B is not here: 1.7B is offered, not taken
    [advising, ['qwen-tts-1.7B'], null, 'qwen-tts-0.6B', '1.7B'],
    [cloned(), ['qwen-tts-1.7B'], null, 'qwen-tts-0.6B', '1.7B'],
    [preset('qwen_custom_voice'), ['qwen-custom-voice-1.7B'], null, 'qwen-custom-voice-0.6B', '1.7B'],
  ] as [VoiceProfileResponse, string[], PickedModel | null, string, ModelSize?][])
    for (const order of ORDERS) {
      const card: Partial<Known> = { card: '1.7B', small: true };
      const parts: Partial<Known>[] = [{ voice }, card, { models: onDisk(...here) }, { picked }];
      const known = order.reduce<Known>((k, n) => ({ ...k, ...parts[n] }), { voiceId: 'v' });
      const model = chooseModel(known);
      expect([model.name, model.offer, model.insteadOf]).toEqual([used, offer, undefined]);
    }
});

test('a game line: a small card gets 0.6B, a size picked by hand holds, a voice tied to another engine keeps it', () => {
  const models = onDisk('qwen-tts-0.6B', 'qwen-tts-1.7B', 'chatterbox-turbo');
  const line = (voice: VoiceProfileResponse, size: ModelSize | null, small = false) =>
    chooseLineModel({ voiceId: 'v', voice, card: small ? '0.6B' : '1.7B', small, models }, size).name;
  expect(line(cloned('qwen', '1.7B'), null, true)).toBe('qwen-tts-0.6B');
  expect(line(cloned('qwen', '1.7B'), '1.7B', true)).toBe('qwen-tts-1.7B');
  expect(line(cloned('qwen', '1.7B'), '0.6B')).toBe('qwen-tts-0.6B');
  expect(line(cloned(), '0.6B')).toBe('qwen-tts-0.6B');
  expect(line(cloned('qwen', '0.6B'), null)).toBe('qwen-tts-0.6B');
  expect(line(cloned('chatterbox_turbo'), '0.6B')).toBe('chatterbox-turbo');
});

test('a voice tied to a model added by the person keeps it, never Qwen in its place', () => {
  const added = 'added-copy-mine-123456';
  const known = { voiceId: 'v', voice: cloned(added), card: '1.7B' as const };
  expect(chooseLineModel(known, '0.6B')).toEqual({ engine: added, name: added } as never);
  const models = [{ model_name: added, engine: added, downloaded: true, available: false }] as ModelStatus[];
  expect(chooseModel({ ...known, models }).engine).toBe('qwen'); // it cannot run here
});

test('an added model picked for the lines speaks for the voices of Qwen, until it is removed', () => {
  const added = 'added-copy-mine-123456';
  const models = [{ model_name: added, engine: added, downloaded: true, available: true }] as ModelStatus[];
  const known = { voiceId: 'v', voice: cloned(null), card: '1.7B' as const };
  expect(chooseLineModel({ ...known, models }, added).name).toBe(added);
  expect(chooseLineModel({ ...known, models: [] }, added).engine).toBe('qwen');
  expect(chooseLineModel({ ...known, voice: cloned('chatterbox_turbo'), models }, added).engine).toBe('chatterbox_turbo');
});

test('an engine that cannot run here is never used, even picked by hand', () => {
  const models = onDisk('chatterbox-turbo').map((m) =>
    m.model_name === 'chatterbox-turbo' ? { ...m, engine: 'chatterbox_turbo', available: false } : m,
  );
  const known = { voiceId: 'v', voice: cloned('chatterbox_turbo'), card: '0.6B' as const, models };
  expect(chooseModel(known).name).toBe('qwen-tts-0.6B');
  expect(chooseModel({ ...known, picked: hand('chatterbox_turbo') }).name).toBe('qwen-tts-0.6B');
});

test('only the voice can raise the alert, the optional models never do', () => {
  const all = (speech: string) =>
    ['speech', 'dictation', 'transcription', 'writing_help'].map((id) => ({
      id,
      state: id === 'speech' ? speech : 'error',
    })) as CapabilityReadiness[];
  expect(needsAttention(all('ready'))).toBe(false);
  expect(needsAttention(all('not_downloaded'))).toBe(true);
  expect(all('error').map((c) => dotClass(c, false) === 'bg-destructive')).toEqual([
    true,
    false,
    false,
    false,
  ]);
});
