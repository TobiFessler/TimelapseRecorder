import type { LucideIcon } from "lucide-react";
import type { FormEvent, ReactNode } from "react";
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { type IntervalInput, PRESETS, type Unit } from "./interval";

const UNIT_NAMES: Record<Unit, string> = { s: "Sekunden", min: "Minuten" };

/** A form in a sheet from the bottom, where a thumb reaches it. */
export function FormSheet({
  trigger,
  title,
  description,
  submitLabel,
  submitIcon: SubmitIcon,
  busy,
  open,
  onOpenChange,
  onSubmit,
  children,
}: {
  trigger: ReactNode;
  title: string;
  description: ReactNode;
  submitLabel: string;
  submitIcon: LucideIcon;
  busy: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: () => void;
  children: ReactNode;
}) {
  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit();
  }
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetTrigger asChild>{trigger}</SheetTrigger>
      <SheetContent
        side="bottom"
        className="mx-auto max-w-xl rounded-t-xl pb-[env(safe-area-inset-bottom)]"
      >
        <form onSubmit={submit} noValidate>
          <SheetHeader>
            <SheetTitle>{title}</SheetTitle>
            <SheetDescription>{description}</SheetDescription>
          </SheetHeader>
          <div className="space-y-4 px-4">{children}</div>
          <SheetFooter>
            <Button type="submit" disabled={busy}>
              <SubmitIcon data-icon="inline-start" />
              {submitLabel}
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  );
}

/** The server's text under a field; the field names it by `id`. */
function FieldError({ id, text }: { id: string; text?: string }) {
  if (text === undefined) return null;
  return (
    <p id={id} className="text-sm text-destructive">
      {text}
    </p>
  );
}

export function TitleField({
  value,
  onChange,
  error,
}: {
  value: string;
  onChange: (value: string) => void;
  error?: string;
}) {
  const id = useId();
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>Titel</Label>
      <Input
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        maxLength={80}
        autoComplete="off"
        aria-invalid={error !== undefined}
        aria-describedby={error === undefined ? undefined : `${id}-error`}
      />
      <FieldError id={`${id}-error`} text={error} />
    </div>
  );
}

/** Presets for a tap, or a free amount in seconds or minutes. */
export function IntervalField({
  value,
  onChange,
  error,
}: {
  value: IntervalInput;
  onChange: (value: IntervalInput) => void;
  error?: string;
}) {
  const id = useId();
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>Intervall</Label>
      <div className="grid grid-cols-5 gap-2">
        {PRESETS.map((preset) => {
          const chosen =
            preset.amount === value.amount && preset.unit === value.unit;
          return (
            <Button
              key={`${preset.amount} ${preset.unit}`}
              type="button"
              variant={chosen ? "default" : "outline"}
              aria-pressed={chosen}
              className="px-1"
              onClick={() => onChange(preset)}
            >
              {preset.amount} {preset.unit}
            </Button>
          );
        })}
      </div>
      <div className="flex gap-2">
        <Input
          id={id}
          value={value.amount}
          onChange={(event) =>
            onChange({ ...value, amount: event.target.value })
          }
          inputMode="decimal"
          autoComplete="off"
          className="font-mono"
          aria-invalid={error !== undefined}
          aria-describedby={error === undefined ? undefined : `${id}-error`}
        />
        {(Object.keys(UNIT_NAMES) as Unit[]).map((unit) => (
          <Button
            key={unit}
            type="button"
            variant={value.unit === unit ? "default" : "outline"}
            aria-pressed={value.unit === unit}
            aria-label={UNIT_NAMES[unit]}
            className="w-14"
            onClick={() => onChange({ ...value, unit })}
          >
            {unit}
          </Button>
        ))}
      </div>
      <FieldError id={`${id}-error`} text={error} />
    </div>
  );
}
