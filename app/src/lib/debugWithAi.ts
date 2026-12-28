import { create } from 'zustand';
import type { PlatformLifecycle } from '@/platform/types';
import { useServerStore } from '@/stores/serverStore';

/** What the last errors of the screen said. Kept here only, the report takes out what is private. */
const errors: string[] = [];

export function noteScreenError(error: unknown) {
  const text =
    error instanceof Error
      ? `${error.name}: ${error.message}${error.stack ? ` ${error.stack.split('\n')[1] ?? ''}` : ''}`
      : String(error);
  if (errors[errors.length - 1] !== text) errors.push(text.slice(0, 500));
  if (errors.length > 5) errors.shift();
}

if (typeof window !== 'undefined') {
  window.addEventListener('error', (event) => noteScreenError(event.error ?? event.message));
  window.addEventListener('unhandledrejection', (event) => noteScreenError(event.reason));
}

interface DebugStore {
  open: boolean;
  /** The text of the error the person was reading, if there was one. */
  error: string;
  show: (error?: string) => void;
  close: () => void;
}

export const useDebugStore = create<DebugStore>((set) => ({
  open: false,
  error: '',
  show: (error = '') => set({ open: true, error }),
  close: () => set({ open: false }),
}));

/** The report, from the server, or from the window when the server does not answer. */
export async function getReport(lifecycle: PlatformLifecycle, error: string): Promise<string> {
  const screen = {
    page: window.location.pathname.slice(0, 200),
    error: error.slice(0, 2000),
    errors: [...errors],
  };
  try {
    const answer = await fetch(`${useServerStore.getState().serverUrl}/report`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(screen),
      signal: AbortSignal.timeout(30_000),
    });
    if (answer.ok) return await answer.text();
    noteScreenError(`/report answered ${answer.status}`);
  } catch (problem) {
    noteScreenError(problem);
  }
  if (lifecycle.problemReport) return lifecycle.problemReport(JSON.stringify(screen));
  throw new Error('The server does not answer, and a browser cannot read this PC by itself.');
}

/** Adds what the person says they were doing, in their words. */
export function withStory(report: string, story: string): string {
  const told = story.trim();
  if (!told) return report;
  const quoted = told
    .split('\n')
    .map((line) => `> ${line}`)
    .join('\n');
  const place = '# Facts\n';
  const text = `## What the person was doing, in their words\n${quoted}\n\n`;
  return report.includes(place)
    ? report.replace(place, () => `${text}${place}`)
    : `${text}${report}`;
}
