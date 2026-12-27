import { expect, test } from 'bun:test';
import { groupVoices } from './tones';

// the list arrives newest first: « Guard (neutral) » before « Guard »
test('no voice disappears, whatever the order the list arrives in', () => {
  for (const names of [
    ['Guard (neutral)', 'Guard'],
    ['Guard (calm)', 'Guard (neutral)', 'Guard'],
  ]) {
    const voices = groupVoices(names.map((name) => ({ id: name, name })));
    const shown = voices.flatMap((voice) => Object.values(voice.tones).map((profile) => profile?.name));
    expect(shown.sort()).toEqual([...names].sort());
  }
});
