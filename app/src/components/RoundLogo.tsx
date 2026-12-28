import { cn } from '@/lib/utils/cn';

/** The round badge of the public page: two letters, a green ring, a short green line. The name is written next to it. */
export function RoundLogo({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        'flex h-14 w-14 shrink-0 flex-col items-center justify-center gap-[0.2em] rounded-full border-[3px] border-accent bg-sidebar font-display text-lg leading-none text-white shadow-[0_0_12px_hsl(var(--accent)/0.55)]',
        className,
      )}
    >
      VS
      <span className="h-0.5 w-[1em] bg-accent" />
    </span>
  );
}
