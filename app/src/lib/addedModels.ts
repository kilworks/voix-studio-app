/**
 * A model added by the person has an engine of its own, `added-<copy|voices|design>-<name>-<6 characters>`,
 * given by backend/services/added_models.py. An engine of backend/engines has the same name without the characters.
 * The middle word says how it gets its voice.
 */
import type { AddedModel, ModelStatus } from '@/lib/api/types';

export type AddedEngine = `added-${string}`;

export const isAdded = (engine: string | undefined): engine is AddedEngine =>
  !!engine?.startsWith('added-');

export const addedCan = (engine: string | undefined, what: 'copy' | 'voices' | 'design'): boolean =>
  !!engine?.startsWith(`added-${what}-`);

const facts = new Map<string, AddedModel>();

/** Keeps what the server says of them, for what is decided from an engine name alone. */
export function rememberAdded(models: ModelStatus[]): void {
  facts.clear();
  for (const m of models) if (m.added) facts.set(m.model_name, m.added);
}

export const addedFacts = (engine: string | undefined): AddedModel | undefined =>
  facts.get(engine ?? '');

/** Its name when the list of models is not at hand, or no longer has it. */
export const addedName = (engine: string): string =>
  engine.replace(/^added-(copy|voices|design)-(.+?)(-[0-9a-f]{6})?$/, '$2');
