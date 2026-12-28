import { expect, test } from 'bun:test';
import { usePlayerStore } from '../stores/playerStore';

test('asking for the sound already in the player starts it again', () => {
  const play = (url: string) => usePlayerStore.getState().setAudioWithAutoPlay(url, 'a', null, 'A');
  play('/audio/a');
  // still loading: the player starts it by itself when it is ready
  expect(usePlayerStore.getState().shouldRestart).toBe(false);
  usePlayerStore.getState().setDuration(3);
  play('/audio/a');
  expect(usePlayerStore.getState().shouldRestart).toBe(true);
  play('/audio/b');
  expect(usePlayerStore.getState().shouldRestart).toBe(false);
  expect(usePlayerStore.getState().shouldAutoPlay).toBe(true);
});
