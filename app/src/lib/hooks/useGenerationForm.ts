import i18n from '@/i18n';
import { zodResolver } from '@hookform/resolvers/zod';
import { useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import * as z from 'zod';
import { useToast } from '@/components/ui/use-toast';
import type { EffectConfig } from '@/lib/api/types';
import { engineSupportsInstruct } from '@/lib/constants/engines';
import { LANGUAGE_CODES, type LanguageCode } from '@/lib/constants/languages';
import { useGeneration } from '@/lib/hooks/useGeneration';
import { READINESS_QUERY_KEY } from '@/lib/hooks/useReadiness';
import { useGenerationSettings } from '@/lib/hooks/useSettings';
import { useSpeechModel } from '@/lib/hooks/useSpeechModel';
import { useGenerationStore } from '@/stores/generationStore';

const generationSchema = z.object({
  text: z.string().min(1, '').max(50000),
  language: z.enum(LANGUAGE_CODES as [LanguageCode, ...LanguageCode[]]),
  seed: z.number().int().optional(),
  instruct: z.string().max(500).optional(),
  personality: z.boolean().optional(),
});

export type GenerationFormValues = z.infer<typeof generationSchema>;

interface UseGenerationFormOptions {
  onSuccess?: (generationId: string, all: string[]) => void;
  /** Shows the refusal itself, instead of a message that goes away. */
  onRefused?: (reason: string) => void;
  /** Keep the text after sending it, to change a setting and make it again. */
  keepText?: boolean;
  defaultValues?: Partial<GenerationFormValues>;
  getEffectsChain?: () => EffectConfig[] | undefined;
}

export function useGenerationForm(options: UseGenerationFormOptions = {}) {
  const { toast } = useToast();
  const generation = useGeneration();
  const addPendingGeneration = useGenerationStore((state) => state.addPendingGeneration);
  const { settings: genSettings } = useGenerationSettings();
  const maxChunkChars = genSettings?.max_chunk_chars ?? 800;
  const crossfadeMs = genSettings?.crossfade_ms ?? 50;
  const normalizeAudio = genSettings?.normalize_audio ?? true;
  const model = useSpeechModel();
  const queryClient = useQueryClient();

  const form = useForm<GenerationFormValues>({
    resolver: zodResolver(generationSchema),
    defaultValues: {
      text: '',
      language: 'en',
      seed: undefined,
      instruct: '',
      personality: false,
      ...options.defaultValues,
    },
  });

  async function handleSubmit(
    data: GenerationFormValues,
    selectedProfileId: string | null,
    takes = 1,
  ): Promise<void> {
    if (!selectedProfileId) {
      toast({
        title: i18n.t('generation.noVoiceSelected'),
        variant: 'destructive',
      });
      return;
    }

    const all: string[] = [];
    try {
      const { engine } = model;
      const supportsInstruct = engineSupportsInstruct(engine);
      const effectsChain = options.getEffectsChain?.();
      // This now returns immediately with status="generating"
      const request = {
        profile_id: selectedProfileId,
        text: data.text,
        language: data.language,
        seed: data.seed,
        model_size: model.size,
        engine,
        instruct: supportsInstruct ? data.instruct || undefined : undefined,
        personality: data.personality || undefined,
        max_chunk_chars: maxChunkChars,
        crossfade_ms: crossfadeMs,
        normalize: normalizeAudio,
        // an empty chain is a choice (« no effects »); undefined follows the voice
        effects_chain: effectsChain,
        // A missing model shows the readiness banner; it is never fetched silently.
        require_downloaded: true,
      };
      // Each take is its own generation, so each can be kept or thrown away
      let result = await generation.mutateAsync(request);
      all.push(result.id);
      addPendingGeneration(result.id);
      for (let take = 1; take < takes; take++) {
        result = await generation.mutateAsync({ ...request, seed: undefined });
        all.push(result.id);
        addPendingGeneration(result.id);
      }

      // Reset form immediately — user can start typing again
      form.reset({
        text: options.keepText ? data.text : '',
        language: data.language,
        seed: undefined,
        instruct: '',
        personality: data.personality,
      });
      options.onSuccess?.(result.id, all);
    } catch (error) {
      // the versions accepted before the refusal are being made: show them
      if (all.length) options.onSuccess?.(all[all.length - 1], all);
      queryClient.invalidateQueries({ queryKey: READINESS_QUERY_KEY });
      queryClient.invalidateQueries({ queryKey: ['server', 'health'] });
      if (options.onRefused) {
        options.onRefused(error instanceof Error ? error.message : '');
        return;
      }
      toast({
        title: i18n.t('studio.result.failed'),
        description: error instanceof Error ? error.message : undefined,
        variant: 'destructive',
      });
    }
  }

  return {
    form,
    model,
    handleSubmit,
    isPending: generation.isPending,
  };
}
