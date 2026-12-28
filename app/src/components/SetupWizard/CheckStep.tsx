import { useGpuSetup } from '@/lib/hooks/useGpuSetup';
import { AlertTriangle, CheckCircle2, Loader2, XCircle } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { SetupCheck, SetupProbe, SetupProbeId } from '@/lib/api/types';
import { cn } from '@/lib/utils/cn';

const PROBE_ORDER: SetupProbeId[] = ['os', 'ram', 'disk', 'cache', 'accelerator', 'network'];

const ACCELERATOR_LABELS: Record<string, string> = {
  cuda: 'CUDA',
  rocm: 'ROCm',
  mps: 'Apple Metal (MPS)',
  mlx: 'Apple Metal (MLX)',
  xpu: 'Intel XPU',
  directml: 'DirectML',
};

interface CheckStepProps {
  check: SetupCheck | undefined;
  isFetching: boolean;
  error: Error | null;
}

export function CheckStep({ check, isFetching, error }: CheckStepProps) {
  const { t } = useTranslation();
  const probes = new Map(check?.probes.map((p) => [p.id, p]));

  const gpu = useGpuSetup().data;

  const blocked = !isFetching && [...probes.values()].some((probe) => probe.status === 'error');

  return (
    <div className="space-y-4">
      <p role="status" className="text-lg font-semibold">
        {t(
          isFetching ? 'setup.check.running' : blocked ? 'setup.check.blocked' : 'setup.check.fine',
        )}
      </p>
      <details open={blocked}>
        <summary className="cursor-pointer rounded-md py-1 font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          {t('setup.check.details')}
        </summary>
        <div className="rounded-md border border-border/60 divide-y divide-border/60">
          {PROBE_ORDER.map((id) => {
            const probe = probes.get(id);
            return (
              <div key={id} className="flex items-start gap-3 px-4 py-3">
                <ProbeIcon status={probe && !isFetching ? probe.status : undefined} />
                <div className="w-32 shrink-0 text-sm font-medium">
                  {t(`setup.check.probe.${id}`)}
                </div>
                <div
                  className={cn(
                    'min-w-0 flex-1 text-sm',
                    probe?.status === 'warn' && !isFetching
                      ? 'text-foreground '
                      : probe?.status === 'error' && !isFetching
                        ? 'text-destructive'
                        : 'text-muted-foreground',
                  )}
                >
                  {probe && !isFetching ? (
                    <span className="break-words">
                      {/* an NVIDIA card waiting for its engine is not « runs on the CPU » */}
                      {id === 'accelerator' && gpu?.nvidia && !gpu.active && gpu.card_usable
                        ? t('gpuSetup.row', { name: gpu.nvidia.name })
                        : describeProbe(probe, t)}
                    </span>
                  ) : (
                    <span>{t('setup.check.running')}</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </details>

      {error && (
        <p className="text-sm text-destructive">
          {t('setup.check.failed', { error: error.message })}
        </p>
      )}
    </div>
  );
}

function ProbeIcon({ status }: { status?: SetupProbe['status'] }) {
  if (!status)
    return <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-muted-foreground" />;
  if (status === 'ok') return <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-accent" />;
  if (status === 'warn')
    return <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-foreground" />;
  return <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />;
}

function describeProbe(
  probe: SetupProbe,
  t: (key: string, options?: Record<string, unknown>) => string,
): string {
  const d = probe.detail;
  switch (probe.id) {
    case 'ram':
      return probe.status === 'warn'
        ? t('setup.check.ramLow', { value: probe.value })
        : (probe.value?.replace('GB', t('setup.check.gigabyte')) ?? t('common.unknown'));
    case 'disk': {
      const free =
        typeof d.free_mb === 'number'
          ? t('setup.check.freeSpace', { value: (d.free_mb / 1000).toFixed(1) })
          : t('common.unknown');
      return probe.status === 'ok' ? free : t('setup.check.diskLow', { value: free });
    }
    case 'cache':
      return d.writable
        ? `${t('setup.check.cacheWritable')} · ${probe.value}`
        : t('setup.check.cacheNotWritable', { error: d.error ?? probe.value });
    case 'accelerator': {
      if (d.self_test_status === 'pending') return t('setup.check.selfTestPending');
      if (d.fallback_to_cpu)
        return t('setup.check.selfTestFailed', {
          reason: (d.reason as string | null) ?? '',
        }).trim();
      const kind = d.kind as string | null;
      if (!kind) return t('setup.check.cpuOnly');
      const label = ACCELERATOR_LABELS[kind] ?? kind;
      return d.name ? `${label} · ${d.name}` : label;
    }
    case 'network': {
      if (!d.reachable) return t('setup.check.networkOffline', { host: probe.value });
      if (d.latency_ms == null) return t('setup.check.networkDeferred', { host: probe.value });
      const key = probe.status === 'warn' ? 'setup.check.networkSlow' : 'setup.check.networkOk';
      return t(key, { host: probe.value, latency: d.latency_ms });
    }
    default:
      return probe.value ?? t('common.unknown');
  }
}
