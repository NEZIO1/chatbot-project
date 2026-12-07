"use client";

import { useId, type KeyboardEvent } from "react";
import { SendHorizontal } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { countCharacters } from "@/lib/characters";
import { cn } from "@/lib/utils";

const MAX_CHARACTERS = 1000;

type MessageComposerProps = {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  disabled?: boolean;
  placeholder?: string;
};

/**
 * The question field used on both the empty state (`/`) and an open
 * conversation (`/c/[id]`). Enter sends the question, Shift+Enter inserts a
 * newline — the count below the field uses `countCharacters` (lib/
 * characters.ts), matching the backend's limit, not `value.length`.
 */
export function MessageComposer({
  value,
  onChange,
  onSubmit,
  disabled,
  placeholder,
}: MessageComposerProps) {
  const id = useId();
  const count = countCharacters(value);
  const overLimit = count > MAX_CHARACTERS;
  const canSubmit = count > 0 && !overLimit && !disabled;

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (canSubmit) {
        onSubmit();
      }
    }
  }

  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (canSubmit) {
          onSubmit();
        }
      }}
    >
      <label htmlFor={id} className="sr-only">
        Sua pergunta
      </label>
      <Textarea
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={handleKeyDown}
        placeholder={placeholder ?? "Pergunte sobre os diários de Contagem ou Betim..."}
        rows={2}
        disabled={disabled}
        aria-describedby={`${id}-count`}
      />
      <div className="flex items-center justify-between gap-2">
        <span
          id={`${id}-count`}
          className={cn("text-xs", overLimit ? "text-destructive" : "text-muted-foreground")}
        >
          {count} / {MAX_CHARACTERS}
        </span>
        <Button type="submit" size="sm" disabled={!canSubmit}>
          <SendHorizontal className="h-4 w-4" aria-hidden="true" />
          Enviar
        </Button>
      </div>
    </form>
  );
}
