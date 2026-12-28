import { expect, test } from 'bun:test';
import { withStory } from './debugWithAi';

test('the words of the person go before the facts, quoted, and change nothing else', () => {
  const report = '# Report\n\n# Facts\n\nport 1\n';
  expect(withStory(report, '  ')).toBe(report);
  expect(withStory(report, 'I pressed\n$& Generate')).toBe(
    '# Report\n\n## What the person was doing, in their words\n> I pressed\n> $& Generate\n\n# Facts\n\nport 1\n',
  );
});
