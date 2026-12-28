import * as SliderPrimitive from '@radix-ui/react-slider';
import * as React from 'react';
import { cn } from '@/lib/utils/cn';

const Slider = React.forwardRef<
  React.ElementRef<typeof SliderPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof SliderPrimitive.Root> & {
    /** Fill from this value instead of the left end, for a slider with a neutral middle. */
    origin?: number;
  }
>(
  (
    {
      className,
      origin,
      'aria-label': label,
      'aria-labelledby': labelledBy,
      'aria-valuetext': valueText,
      ...props
    },
    ref,
  ) => {
    const { min = 0, max = 100, value } = props;
    const at = (v: number) => ((v - min) / (max - min)) * 100;
    const [from, to] = [at(origin ?? min), at(value?.[0] ?? min)].sort((a, b) => a - b);
    return (
      <SliderPrimitive.Root
        ref={ref}
        aria-disabled={undefined}
        className={cn('relative flex w-full touch-none select-none items-center', className)}
        {...props}
      >
        <SliderPrimitive.Track className="relative h-2 w-full grow overflow-hidden rounded-full bg-input/50">
          {origin === undefined ? (
            <SliderPrimitive.Range className="absolute h-full bg-primary" />
          ) : (
            <span
              className="absolute h-full bg-primary"
              style={{ left: `${from}%`, width: `${to - from}%` }}
            />
          )}
        </SliderPrimitive.Track>
        {/* the thumb is what a screen reader lands on: the name and the value have to be on it */}
        <SliderPrimitive.Thumb
          aria-label={label}
          aria-labelledby={labelledBy}
          aria-valuetext={valueText}
          className="block h-0 w-0 outline-none disabled:pointer-events-none disabled:opacity-50 after:block after:h-5 after:w-5 after:rounded-full after:border-2 after:border-primary after:bg-background after:ring-offset-background after:transition-colors after:absolute after:top-1/2 after:left-1/2 after:-translate-x-1/2 after:-translate-y-1/2 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-offset-2"
        />
      </SliderPrimitive.Root>
    );
  },
);
Slider.displayName = SliderPrimitive.Root.displayName;

export { Slider };
