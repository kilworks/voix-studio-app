import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { apiClient } from '@/lib/api/client';

/** Said where a line is spoken: this model is a server elsewhere, and what is sent to it. */
export function LeavesPc({ engine }: { engine: string | undefined }) {
  const { t } = useTranslation();
  const { data } = useQuery({
    queryKey: ['modelStatus'],
    queryFn: () => apiClient.getModelStatus(),
  });
  const added = data?.models.find((m) => m.model_name === engine)?.added;
  if (!added?.leaves_pc) return null;
  return (
    <p className="break-words border border-input px-3 py-2 text-sm font-semibold">
      {t(`models.leaves.${added.can === 'copy' ? 'copy' : 'voices'}`, { address: added.address })}
    </p>
  );
}
