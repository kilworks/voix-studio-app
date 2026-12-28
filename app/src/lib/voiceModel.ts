import type { GenerationRequest, ModelStatus, VoiceProfileResponse } from '@/lib/api/types';
import { type AddedEngine, addedCan, isAdded } from '@/lib/addedModels';
import { ENGINE_OPTIONS, ttsModelName } from '@/lib/constants/engines';

export type ModelSize = '1.7B' | '0.6B';
/** What can be picked on the page of the game lines: a size of Qwen, or an added model. */
export type LinesModel = ModelSize | AddedEngine;
export type Engine = NonNullable<GenerationRequest['engine']>;
type Voice = Pick<
  VoiceProfileResponse,
  'own_engine' | 'own_model_size' | 'voice_type' | 'preset_engine'
>;

/** A model picked by hand, and the voice it was picked for. */
export interface PickedModel {
  voiceId: string | null;
  engine: Engine;
  size?: ModelSize;
}

/** What is known so far: each part arrives when it can, in any order. */
export interface Known {
  voiceId?: string | null;
  voice?: Voice | null;
  picked?: PickedModel | null;
  /** The size advised for the graphics card. */
  card?: ModelSize | null;
  /** The card has too little memory for the 1.7B models: only the person can choose one. */
  small?: boolean;
  models?: Pick<ModelStatus, 'model_name' | 'downloaded' | 'available' | 'engine'>[];
}

export interface SpeechModel {
  engine: Engine;
  size?: ModelSize;
  /** Its name in /models/status. */
  name: string;
  /** The size advised, when it is not on this computer and this one is used in its place. */
  insteadOf?: ModelSize;
  /** The other size, on this computer, when the one to use is not: offered, never taken. */
  offer?: ModelSize;
}

/** Engines that support cloned (reference audio) profiles. */
const CLONING_ENGINES = new Set([
  'qwen',
  'luxtts',
  'chatterbox',
  'chatterbox_turbo',
  'tada',
  'omnivoice',
]);
/** Engines that synthesise a voice from a written description. */
const DESIGN_ENGINES = new Set(['qwen_voice_design']);
const SIZED_ENGINES = new Set(['qwen', 'qwen_custom_voice']);

export function isProfileCompatibleWithEngine(
  profile: Pick<Voice, 'voice_type' | 'preset_engine'>,
  engine: string,
): boolean {
  const voiceType = profile.voice_type || 'cloned';
  if (voiceType === 'preset') return profile.preset_engine === engine;
  if (voiceType === 'cloned') return CLONING_ENGINES.has(engine) || addedCan(engine, 'copy');
  if (voiceType === 'designed') return DESIGN_ENGINES.has(engine) || addedCan(engine, 'design');
  return true;
}

/**
 * The model that speaks, the only place that decides it: the one picked by hand, else the one advised by the voice,
 * else the one for the graphics card. An advised size that is not on this computer gives way to the other size of the
 * same engine when that one is here; a size picked by hand never does. On a card too small for 1.7B, only the hand
 * picks 1.7B: neither the voice nor an absent 0.6B does.
 *
 * It keeps nothing: call it again with what is known now, so the order in which things arrive cannot matter.
 */
export function chooseModel({ voiceId, voice, picked, card, small, models }: Known): SpeechModel {
  const own = voice?.own_engine as Engine | null | undefined;
  const works = (engine: string) =>
    // the server already checked the engine of the voice; before the list arrives, an added one is not known to be missing
    (engine === own ||
      (isAdded(engine)
        ? !models || models.some((m) => m.model_name === engine)
        : ENGINE_OPTIONS.some((o) => o.engine === engine))) &&
    !models?.some((m) => m.engine === engine && m.available === false) &&
    (!voice || engine === own || isProfileCompatibleWithEngine(voice, engine));
  // Picked for another voice, it stays for the voices that advise nothing else
  const stays =
    picked?.voiceId === (voiceId ?? null) ||
    !voice?.own_engine ||
    (voice.own_engine === picked?.engine && !voice.own_model_size);
  const pick = picked && stays && works(picked.engine) ? picked : null;

  const engine =
    pick?.engine ??
    [own, 'qwen' as const, ...ENGINE_OPTIONS.map((o) => o.engine)].find((e) => e && works(e)) ??
    own ??
    'qwen';
  if (!SIZED_ENGINES.has(engine)) {
    // a model added by the person has the name of its engine
    const listed = ENGINE_OPTIONS.some((o) => o.engine === engine);
    return { engine, name: listed ? ttsModelName(engine, undefined) : engine };
  }

  const advised = own === engine ? voice?.own_model_size : null;
  const wanted = pick?.size ?? (small ? '0.6B' : (advised ?? card ?? '1.7B'));
  const other = wanted === '1.7B' ? '0.6B' : '1.7B';
  const here = (size: ModelSize) =>
    !!models?.some((m) => m.model_name === ttsModelName(engine, size) && m.downloaded);
  const onlyOther = !here(wanted) && here(other);
  const size = onlyOther && !pick?.size && !small ? other : wanted;
  return {
    engine,
    size,
    name: ttsModelName(engine, size),
    insteadOf: size === wanted ? undefined : wanted,
    offer: onlyOther && size === wanted ? other : undefined,
  };
}

/**
 * The model of one game line. The one picked on that page, a size of Qwen or an added model, is for all the voices Qwen
 * speaks for; a voice tied to another engine keeps it.
 */
export const chooseLineModel = (known: Known, model: LinesModel | null): SpeechModel =>
  chooseModel(
    model && (known.voice?.own_engine ?? 'qwen') === 'qwen'
      ? {
          ...known,
          picked: {
            voiceId: known.voiceId ?? null,
            ...(isAdded(model) ? { engine: model } : { engine: 'qwen' as const, size: model }),
          },
        }
      : known,
  );
