import { create } from 'zustand';
import type { EffectConfig } from '@/lib/api/types';
import { useUIStore } from './uiStore';

/** What the person can undo: the voice (its tone included) and the timbre. */
interface Settings {
  profileId: string | null;
  /** null follows the timbre kept with the voice */
  chain: EffectConfig[] | null;
}

interface StudioStore {
  text: string;
  setText: (text: string) => void;
  chain: EffectConfig[] | null;
  /**
   * The timbre the person has just chosen, and for which voice. A sound shown takes it only when it is of that
   * voice: it never follows a voice or a timbre that changed for another reason.
   */
  asked: { profileId: string | null; chain: EffectConfig[] } | null;
  past: Settings[];
  future: Settings[];
  /** `kept`: the timbre kept with the voice now, so that undoing gives back what was heard. */
  change: (next: Partial<Settings>, kept?: EffectConfig[] | null) => void;
  undo: () => void;
  redo: () => void;
  /** The sounds made by the last press of Generate, and the one shown. */
  takes: string[];
  shown: string | null;
  startedAt: number;
  setTakes: (takes: string[]) => void;
  /** A new Generate starts: what was chosen before is already in it. */
  forgetAsked: () => void;
  show: (id: string | null) => void;
  /** Sounds being made for the example lines, by voice and line. */
  examples: Record<string, { id: string; startedAt: number }>;
  setExample: (key: string, id: string | null) => void;
}

const HISTORY = 50;
const now = (chain: EffectConfig[] | null): Settings => ({
  profileId: useUIStore.getState().selectedProfileId,
  chain,
});

let applying = false;

/** The sounds shown belong to one voice: another voice starts with none. */
function apply(settings: Settings) {
  const other = settings.profileId !== useUIStore.getState().selectedProfileId;
  applying = true;
  useUIStore.getState().setSelectedProfileId(settings.profileId);
  applying = false;
  return {
    chain: settings.chain,
    asked: other || !settings.chain ? null : (settings as StudioStore['asked']),
    ...(other ? { takes: [], shown: null } : {}),
  };
}

export const useStudioStore = create<StudioStore>()((set) => ({
  text: '',
  setText: (text) => set({ text }),
  chain: null,
  asked: null,
  past: [],
  future: [],
  change: (next, kept = null) =>
    set((s) => {
      const before = now(s.chain ?? kept);
      return {
        past: [...s.past, before].slice(-HISTORY),
        future: [],
        ...apply({ ...before, ...next }),
      };
    }),
  undo: () =>
    set((s) => {
      const last = s.past[s.past.length - 1];
      return last
        ? { past: s.past.slice(0, -1), future: [now(s.chain), ...s.future], ...apply(last) }
        : s;
    }),
  redo: () =>
    set((s) => {
      const [next, ...future] = s.future;
      return next ? { past: [...s.past, now(s.chain)], future, ...apply(next) } : s;
    }),
  takes: [],
  shown: null,
  startedAt: 0,
  setTakes: (takes) => set({ takes, shown: takes[0] ?? null, startedAt: Date.now() }),
  forgetAsked: () => set({ asked: null }),
  show: (shown) => set({ shown }),
  examples: {},
  setExample: (key, id) =>
    set((s) => {
      const { [key]: _, ...others } = s.examples;
      return { examples: id ? { ...others, [key]: { id, startedAt: Date.now() } } : others };
    }),
}));

// Another screen chose the voice (Stories does): the timbre chosen here was for the voice before
useUIStore.subscribe((ui, before) => {
  if (!applying && ui.selectedProfileId !== before.selectedProfileId)
    useStudioStore.setState({ chain: null, asked: null });
});
