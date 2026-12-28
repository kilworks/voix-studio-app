import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useToast } from '@/components/ui/use-toast';
import { apiClient } from '@/lib/api/client';
import type { HistoryResponse } from '@/lib/api/types';

export const isRunning = (sound?: HistoryResponse) =>
  sound?.status === 'loading_model' || sound?.status === 'generating';

/** One sound, followed until it is finished. */
export function useSound(id: string | null | undefined) {
  return useQuery({
    queryKey: ['history', 'sound', id],
    queryFn: () => apiClient.getGeneration(id ?? ''),
    enabled: !!id,
    refetchInterval: (query) => (isRunning(query.state.data) ? 1000 : false),
  });
}

export function useCancelSound() {
  const client = useQueryClient();
  const { toast } = useToast();
  return useMutation({
    mutationFn: (id: string) =>
      apiClient.cancelGeneration(id).catch(async (refused) => {
        // finished in the meantime: nothing is left to stop, and that is no error
        if (isRunning(await apiClient.getGeneration(id))) throw refused;
      }),
    onError: (error: Error) => toast({ title: error.message, variant: 'destructive' }),
    onSettled: () => client.invalidateQueries({ queryKey: ['history'] }),
  });
}

/** The version heard, and the clean take it was made from. */
export function versionsOf(sound?: HistoryResponse) {
  const all = sound?.versions ?? [];
  const heard = all.find((v) => v.is_default) ?? all[0];
  const clean = heard?.effects_chain?.length
    ? (all.find((v) => v.id === heard.source_version_id) ??
      all.find((v) => !v.effects_chain?.length))
    : heard;
  return { heard, clean };
}
