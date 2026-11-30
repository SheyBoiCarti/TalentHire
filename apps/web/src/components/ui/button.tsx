import { Button as ButtonPrimitive } from "@base-ui/react/button"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "cn"

const variants = cva(
  "workspace-action group/button inline-flex min-h-9 items-center justify-center rounded-[5px] border border-transparent px-3 text-[13px] font-medium select-none transition-colors disabled:pointer-events-none disabled:opacity-45 aria-invalid:border-destructive max-md:min-h-11 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary-hover",
        outline: "border-input-border bg-surface text-foreground hover:bg-hover aria-expanded:bg-selected aria-pressed:bg-selected",
        secondary: "border-control bg-selected text-foreground font-semibold hover:bg-selected aria-expanded:bg-selected aria-pressed:bg-selected",
        ghost: "text-foreground hover:bg-hover aria-expanded:bg-selected aria-pressed:bg-selected",
        destructive: "border-input-border bg-surface text-danger hover:bg-hover hover:border-danger",
        link: "workspace-link min-h-0 border-0 px-0 font-semibold text-primary hover:text-primary-hover hover:underline max-md:min-h-11",
      },
      size: {
        default:
          "h-9 gap-[7px] px-3 max-md:h-auto has-data-[icon=inline-end]:pr-2.5 has-data-[icon=inline-start]:pl-2.5",
        xs: "h-7 min-h-7 gap-1 rounded px-2 text-xs max-md:min-h-11 in-data-[slot=button-group]:rounded has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5",
        sm: "h-8 min-h-8 gap-1.5 rounded px-2.5 text-[13px] max-md:min-h-11 in-data-[slot=button-group]:rounded has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2",
        lg: "h-10 gap-1.5 px-3.5 has-data-[icon=inline-end]:pr-3 has-data-[icon=inline-start]:pl-3",
        icon: "size-9 px-0 max-md:size-11",
        "icon-xs":
          "size-7 min-h-7 px-0 rounded max-md:size-11 in-data-[slot=button-group]:rounded",
        "icon-sm":
          "size-8 min-h-8 px-0 rounded max-md:size-11 in-data-[slot=button-group]:rounded",
        "icon-lg": "size-10 px-0 max-md:size-11",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

function buttonVariants(options?: Parameters<typeof variants>[0]) {
  return cn(variants(options))
}

function Button({
  className,
  variant = "default",
  size = "default",
  ...props
}: ButtonPrimitive.Props & VariantProps<typeof variants>) {
  const classes = buttonVariants({ variant, size })
  return (
    <ButtonPrimitive
      data-slot="button"
      className={typeof className === "function"
        ? (state) => cn(classes, className(state))
        : cn(classes, className)}
      {...props}
    />
  )
}

export { Button, buttonVariants }
