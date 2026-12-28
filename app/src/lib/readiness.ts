import type { CapabilityReadiness } from '@/lib/api/types';

export function isCapabilityUsable(capability: CapabilityReadiness | undefined): boolean {
  return !capability || capability.state === 'ready' || capability.state === 'loading';
}

/** Only the voice is needed to make a sound. Dictation, transcription and writing help are extras. */
export const isOptional = (capability: CapabilityReadiness) => capability.id !== 'speech';

export const needsAttention = (capabilities: CapabilityReadiness[]) =>
  capabilities.some((c) => !isOptional(c) && !isCapabilityUsable(c));

export function dotClass(capability: CapabilityReadiness | undefined, serverDown: boolean): string {
  if (serverDown) return 'bg-destructive';
  if (!capability) return 'bg-muted-foreground/40';
  if (capability.state === 'ready') return 'bg-accent';
  if (capability.state === 'downloading' || capability.state === 'loading')
    return 'bg-foreground/60';
  return isOptional(capability) ? 'bg-muted-foreground/40' : 'bg-destructive';
}
