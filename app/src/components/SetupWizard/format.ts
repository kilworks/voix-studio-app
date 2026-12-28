/** The unit of the download sites, so that the sizes add up on screen. */
export function formatMegabytes(mb: number): string {
  if (mb >= 1000) return `${(mb / 1000).toFixed(1)} GB`;
  return `${Math.round(mb)} MB`;
}

export function formatBytes(bytes: number): string {
  return formatMegabytes(bytes / 1e6);
}

export function formatDuration(seconds: number): string {
  const s = Math.max(1, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  const rest = s % 60;
  return rest ? `${m} min ${rest} s` : `${m} min`;
}

/** Minutes a download takes on a 50 Mb/s line, which the screen says. The real time is shown once it runs. */
export function downloadMinutes(mb: number): number {
  return Math.max(1, Math.ceil((mb * 8) / 50 / 60));
}
