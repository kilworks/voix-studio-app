/** Profiles named « Name (tone) » are one voice « Name » with several tones (same rule as the backend). */

export const TONES = ['neutral', 'calm', 'excited', 'angry', 'laugh'] as const;
export type Tone = (typeof TONES)[number];

const ALIASES: Record<string, Tone> = { neutre: 'neutral', calme: 'calm', excite: 'excited', enerve: 'angry', rire: 'laugh' }; // reads older French files

export function splitTone(name: string): { base: string; tone: Tone } {
  const match = name.match(/^(.+?) \(([^()]+)\)$/);
  const plain = match?.[2].trim().toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '') ?? '';
  const tone = ALIASES[plain] ?? TONES.find((t) => t === plain);
  return match && tone ? { base: match[1], tone } : { base: name, tone: 'neutral' };
}

export function groupVoices<P extends { id: string; name: string }>(profiles: P[]) {
  const voices = new Map<string, Partial<Record<Tone, P>>>();
  // by name, like the server: the list arrives newest first, and « Guard (neutral) » must not take the slot of « Guard »
  for (const profile of [...profiles].sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))) {
    const { base, tone } = splitTone(profile.name);
    // « Guard » and « Guard (neutral) » are two voices: neither replaces the other
    if (voices.get(base)?.[tone]) voices.set(profile.name, { neutral: profile });
    else voices.set(base, { ...voices.get(base), [tone]: profile });
  }
  return [...voices].map(([name, tones]) => ({ name, tones }));
}
