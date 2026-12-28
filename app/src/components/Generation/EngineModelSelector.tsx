import i18n from '@/i18n';
import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { ModelLicenceBadge } from '@/components/ModelLicenceBadge';
import { FormControl } from '@/components/ui/form';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { apiClient } from '@/lib/api/client';
import type { ModelStatus, VoiceProfileResponse } from '@/lib/api/types';
import { ENGINE_OPTIONS, modelLabel } from '@/lib/constants/engines';
import { useSmallGpuVramMb } from '@/lib/hooks/useGpuVram';
import { useSpeechModel } from '@/lib/hooks/useSpeechModel';
import { useUnavailableEngines } from '@/lib/hooks/useUnavailableEngines';
import { cn } from '@/lib/utils/cn';
import {
  type Engine,
  isProfileCompatibleWithEngine,
  type ModelSize,
  type SpeechModel,
} from '@/lib/voiceModel';
import { useUIStore } from '@/stores/uiStore';

const ENGINE_DESCRIPTIONS: Record<string, string> = {
  get qwen() {
    return i18n.t('engines.qwen');
  },
  get qwen_custom_voice() {
    return i18n.t('engines.qwen_custom_voice');
  },
  get qwen_voice_design() {
    return i18n.t('engines.qwen_voice_design');
  },
  get luxtts() {
    return i18n.t('engines.luxtts');
  },
  get chatterbox() {
    return i18n.t('engines.chatterbox');
  },
  get chatterbox_turbo() {
    return i18n.t('engines.chatterbox_turbo');
  },
  get tada() {
    return i18n.t('engines.tada');
  },
  get kokoro() {
    return i18n.t('engines.kokoro');
  },
  get omnivoice() {
    return i18n.t('engines.omnivoice');
  },
};

/** Options that tend to run out of memory on GPUs under SMALL_GPU_VRAM_MB. */
const LARGE_MODEL_VALUES = new Set<string>([
  'qwen:1.7B',
  'qwen_custom_voice:1.7B',
  'qwen_voice_design',
]);

interface EngineOption {
  value: string;
  label: string;
  engine: string;
  modelName: string;
}

/** The engines of backend/engines and the added models are not in ENGINE_OPTIONS: they come with the models' status. */
function getAvailableOptions(added: ModelStatus[], selectedProfile?: VoiceProfileResponse | null) {
  const options: EngineOption[] = [
    ...ENGINE_OPTIONS,
    ...added.map(({ model_name: name, display_name: label }) => ({
      value: name,
      label,
      engine: name,
      modelName: name,
    })),
  ];
  if (!selectedProfile) return options;
  return options.filter((opt) => isProfileCompatibleWithEngine(selectedProfile, opt.engine));
}

interface EngineModelSelectorProps {
  compact?: boolean;
  selectedProfile?: VoiceProfileResponse | null;
}

export function EngineModelSelector({ compact, selectedProfile }: EngineModelSelectorProps) {
  const { t } = useTranslation();
  const { engine, size } = useSpeechModel();
  const selectValue = size ? `${engine}:${size}` : engine;
  const unavailableEngines = useUnavailableEngines();
  const { data: modelStatus } = useQuery({
    queryKey: ['modelStatus'],
    queryFn: () => apiClient.getModelStatus(),
  });
  const modelsByName = useMemo(
    () => new Map<string, ModelStatus>((modelStatus?.models ?? []).map((m) => [m.model_name, m])),
    [modelStatus],
  );
  const availableOptions = getAvailableOptions(
    (modelStatus?.models ?? []).filter((m) => m.added),
    selectedProfile,
  );
  const smallGpuVramMb = useSmallGpuVramMb();
  const voiceId = useUIStore((state) => state.selectedProfileId);
  const pickModel = useUIStore((state) => state.pickModel);

  function handleSelect(value: string) {
    const [engine, size] = value.split(':');
    pickModel({ voiceId, engine: engine as Engine, size: size as ModelSize | undefined });
  }

  const itemClass = compact ? 'text-xs text-muted-foreground' : undefined;
  const triggerClass = compact
    ? 'h-8 text-xs bg-card border-border rounded-md hover:bg-background/50 transition-all'
    : undefined;

  return (
    <Select value={selectValue} onValueChange={handleSelect}>
      <FormControl>
        <SelectTrigger aria-label={t('gameLines.model')} className={cn(triggerClass, '[&_[data-vram-hint]]:hidden')}>
          <SelectValue />
        </SelectTrigger>
      </FormControl>
      <SelectContent side={compact ? 'top' : undefined}>
        {availableOptions.map((opt) => {
          const unavailableReason = unavailableEngines.get(opt.engine);
          const vramHint =
            smallGpuVramMb !== null && !unavailableReason && LARGE_MODEL_VALUES.has(opt.value)
              ? t('generation.modelPicker.vramHint', { gb: (smallGpuVramMb / 1024).toFixed(1) })
              : null;
          return (
            <SelectItem
              key={opt.value}
              value={opt.value}
              className={itemClass}
              disabled={unavailableReason !== undefined}
              // Picking the model already shown keeps it too: the list says nothing about it by itself
              onPointerUp={(e) =>
                e.pointerType === 'mouse' && !e.defaultPrevented && handleSelect(opt.value)
              }
              onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && handleSelect(opt.value)}
            >
              <span className="inline-flex items-center gap-1.5">
                {opt.label}
                {!!modelsByName.get(opt.modelName)?.added &&
                  modelsByName.get(opt.modelName)?.added?.source !== 'app' && (
                    <span className="text-xs text-muted-foreground">{t('models.add.badge')}</span>
                  )}
                <span data-licence>
                  <ModelLicenceBadge
                    licence={modelsByName.get(opt.modelName)?.licence}
                    commercialUse={modelsByName.get(opt.modelName)?.commercial_use}
                  />
                </span>
              </span>
              {unavailableReason && (
                <span className="block text-xs text-muted-foreground">{unavailableReason}</span>
              )}
              {vramHint && (
                <span data-vram-hint className="block text-xs text-foreground ">
                  {vramHint}
                </span>
              )}
            </SelectItem>
          );
        })}
      </SelectContent>
    </Select>
  );
}

/** Says that the size advised is not on this computer, and which one speaks in its place. */
export function ModelInstead({ model, className }: { model: SpeechModel; className?: string }) {
  const { t } = useTranslation();
  if (!model.insteadOf) return null;
  return (
    <p className={cn('whitespace-normal text-xs text-muted-foreground', className)}>
      {t('studio.instead', {
        model: modelLabel(model.engine, model.size),
        advised: modelLabel(model.engine, model.insteadOf),
      })}
    </p>
  );
}

/** Returns a human-readable description for the currently selected engine. */
export function getEngineDescription(engine: string): string {
  return ENGINE_DESCRIPTIONS[engine] ?? '';
}
