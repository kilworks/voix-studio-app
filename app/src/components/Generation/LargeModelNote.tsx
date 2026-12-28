import { useTranslation } from 'react-i18next';
import { useGpuSetup } from '@/lib/hooks/useGpuSetup';

/** Before the 1.7B model is loaded on a PC it can fill. It stays the person's choice. */
export function LargeModelNote({ large }: { large: boolean }) {
  const { t } = useTranslation();
  const gb = useGpuSetup().data?.large_model_ram_gb;
  return (
    <p role="status" className="text-sm empty:hidden">
      {large && gb ? t('generation.modelPicker.largeModel', { gb }) : null}
    </p>
  );
}
