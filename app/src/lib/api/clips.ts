/** « Make a voice from clips »: what the server answers (backend/routes/voice_from_clips.py). */
import { useServerStore } from '@/stores/serverStore';

export interface Clip {
  id: string;
  name: string;
  seconds: number;
  refused: string | null;
  done: string[];
}

export interface Part {
  id: string;
  clip: string;
  seconds: number;
  why_not: string | null;
  words: string | null;
  asked: boolean | null;
  used: boolean;
}

export interface ClipsJob {
  id: string;
  state: 'new' | 'running' | 'stopped' | 'failed' | 'sorted' | 'ready';
  error: string | null;
  code: string | null;
  consent: boolean;
  clips: Clip[];
  stages: string[];
  stage: string | null;
  clip: string | null;
  stopping: boolean;
  left: { seconds: number; sure: boolean; done: number };
  bytes_more: number;
  people?: { number: number; seconds: number; clips: number; example: string }[];
  person?: number;
  parts?: Part[];
  /** line: what the voice says when it is played, absent when there was not enough speech to make one */
  voice: { reasons: string[]; line?: string; clean?: number; needed?: number } | null;
}

export interface Components {
  ready: boolean;
  bytes_missing: number;
  bytes_free: number;
  components: { kind: string; name: string; licence: string; bytes: number; ready: boolean }[];
  download: {
    state: 'running' | 'done' | 'stopped' | 'failed';
    error: string | null;
    code: string | null;
    done: number;
    total: number;
    kind: string;
    left: number | null;
  } | null;
}

export const clipsUrl = (path = '') =>
  `${useServerStore.getState().serverUrl}/voice-from-clips${path}`;

export async function clipsApi<T>(path = '', method = 'GET', body?: unknown): Promise<T> {
  const file = body instanceof Blob;
  const response = await fetch(clipsUrl(path), {
    method,
    headers: file || body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: file ? body : body === undefined ? undefined : JSON.stringify(body),
  }).catch((error) => {
    console.error('voice from clips: no answer', method, path.replace(/\?.*/, ''), error);
    throw new Error('The voice engine does not answer. Restart Voix Studio, then try again.');
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new Error(
      typeof detail === 'string'
        ? detail
        : `The voice engine refused this (code ${response.status}). Try again.`,
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
