import { Slot } from '@radix-ui/react-slot';
import { cva, type VariantProps } from 'class-variance-authority';
import * as React from 'react';
import { cn } from '@/lib/utils/cn';

// A green fill at half strength looks like mud: disabled is an empty button with readable words
const FILLED =
  'font-extrabold uppercase tracking-wide disabled:border disabled:border-input disabled:bg-muted disabled:text-muted-foreground disabled:shadow-none';

const buttonVariants = cva([
    'inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm',
    'font-bold ring-offset-background transition-colors focus-visible:outline-none focus-visible:ring-2',
    'focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none',
    '[&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0'
  ],
  {
    variants: {
      variant: {
        default: `bg-accent text-accent-foreground hover:bg-accent/90 ${FILLED}`,
        // the button that makes a sound: one per screen, the only one that glows
        sound: `bg-sound text-sound-foreground hover:bg-sound/90 enabled:shadow-[0_0_14px_hsl(var(--sound)/0.3)] ${FILLED}`,
        destructive: 'bg-destructive text-destructive-foreground hover:bg-destructive/90 disabled:opacity-50',
        outline: 'border border-input bg-transparent hover:border-accent hover:bg-foreground/10 disabled:opacity-50',
        secondary: 'bg-secondary text-secondary-foreground hover:bg-secondary/80 disabled:opacity-50',
        ghost: 'hover:bg-foreground/10 disabled:opacity-50',
        link: 'text-accent underline-offset-4 hover:underline disabled:opacity-50',
      },
      size: {
        default: 'h-10 px-4 py-2',
        sm: 'h-9 px-3 text-[13px]',
        lg: 'h-12 px-6',
        icon: 'h-10 w-10',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : 'button';
    return (
      <Comp className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props} />
    );
  },
);
Button.displayName = 'Button';

export { Button, buttonVariants };
