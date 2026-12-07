import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/**
 * Merges Tailwind class names, the shadcn/ui convention: `clsx` handles
 * conditional classes, `twMerge` then drops earlier classes a later one
 * overrides (e.g. a caller's `className="text-sm"` replacing a default
 * `text-base`) instead of leaving both in the string.
 */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
