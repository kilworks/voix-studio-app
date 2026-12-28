/** Engine capability sets shared across the generation UI and its form hook. */
import { addedFacts, isAdded } from '@/lib/addedModels';

/**
 * Engine/model options and their display metadata.
 * Adding a new engine means adding one entry here.
 */
export const ENGINE_OPTIONS = [
  { value: 'qwen:1.7B', label: 'Qwen3-TTS 1.7B', engine: 'qwen', modelName: 'qwen-tts-1.7B' },
  { value: 'qwen:0.6B', label: 'Qwen3-TTS 0.6B', engine: 'qwen', modelName: 'qwen-tts-0.6B' },
  {
    value: 'qwen_custom_voice:1.7B',
    label: 'Qwen CustomVoice 1.7B',
    engine: 'qwen_custom_voice',
    modelName: 'qwen-custom-voice-1.7B',
  },
  {
    value: 'qwen_custom_voice:0.6B',
    label: 'Qwen CustomVoice 0.6B',
    engine: 'qwen_custom_voice',
    modelName: 'qwen-custom-voice-0.6B',
  },
  {
    value: 'qwen_voice_design',
    label: 'Qwen VoiceDesign 1.7B',
    engine: 'qwen_voice_design',
    modelName: 'qwen-voice-design-1.7B',
  },
  {
    value: 'chatterbox_turbo',
    label: 'Chatterbox Turbo',
    engine: 'chatterbox_turbo',
    modelName: 'chatterbox-turbo',
  },
  { value: 'kokoro', label: 'Kokoro 82M', engine: 'kokoro', modelName: 'kokoro' },
] as const;

/** The name shown for a model, e.g. Qwen CustomVoice 0.6B. */
export const modelLabel = (engine: string, size?: string) =>
  ENGINE_OPTIONS.find((o) => o.value === (size ? `${engine}:${size}` : engine))?.label ?? engine;

/**
 * Engines whose model actually honours the `instruct` field.
 *
 * Base Qwen3-TTS accepts the kwarg and silently ignores it, so it stays out.
 *
 * The members read the field differently: Qwen CustomVoice and Qwen
 * VoiceDesign take free-form prose ("speak in an angry tone"; VoiceDesign
 * layers it on top of the profile's stored design prompt), while OmniVoice
 * takes a closed vocabulary of attributes ("female, low pitch, british
 * accent") and raises on anything outside it.
 */
export const INSTRUCT_ENGINES: ReadonlySet<string> = new Set([
  'qwen_custom_voice',
  'qwen_voice_design',
  'omnivoice',
]);

/** Whether the given engine should show and forward the instruct field. */
/** The backend model_name (as in /models/status) for an engine and size. */
export function ttsModelName(engine: string | undefined, modelSize: string | undefined): string {
  if (isAdded(engine)) return engine;
  switch (engine) {
    case 'luxtts':
      return 'luxtts';
    case 'chatterbox':
      return 'chatterbox-tts';
    case 'chatterbox_turbo':
      return 'chatterbox-turbo';
    case 'tada':
      return modelSize === '3B' ? 'tada-3b-ml' : 'tada-1b';
    case 'kokoro':
      return 'kokoro';
    case 'qwen_voice_design':
      return 'qwen-voice-design-1.7B';
    case 'omnivoice':
      return 'omnivoice';
    case 'qwen_custom_voice':
      return `qwen-custom-voice-${modelSize === '0.6B' ? '0.6B' : '1.7B'}`;
    default:
      return `qwen-tts-${modelSize === '0.6B' ? '0.6B' : '1.7B'}`;
  }
}

export function engineSupportsInstruct(engine: string | undefined): boolean {
  return !!engine && (INSTRUCT_ENGINES.has(engine) || !!addedFacts(engine)?.instruct);
}
