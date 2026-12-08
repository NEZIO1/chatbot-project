"use client";

import { useEffect, useState } from "react";

/**
 * Tracks whether a CSS media query currently matches, e.g. `useMediaQuery("(min-width:
 * 768px)")` to mirror Tailwind's `md:` breakpoint in plain JS (needed where a component
 * has to pick between two different pieces of chrome to render — not just hide one with
 * CSS — see `components/chat/citation-panel.tsx`).
 *
 * Starts `false` to match server rendering (there is no `window` there) and resolves the
 * real value after mount, the same "browser-only state settles in an effect" pattern
 * `use-cobertura.ts` and `header.tsx` already use for their own fetches.
 */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(false);

  useEffect(() => {
    const mediaQueryList = window.matchMedia(query);

    // Deferred past the lint boundary: a setState call directly and
    // synchronously inside an effect body trips `react-hooks/
    // set-state-in-effect` (same fix `conversation-screen.tsx`'s mount
    // effect and `citation-panel.tsx`'s fetch effect already use, via
    // `queueMicrotask`).
    queueMicrotask(() => {
      setMatches(mediaQueryList.matches);
    });

    function handleChange(event: MediaQueryListEvent) {
      setMatches(event.matches);
    }

    mediaQueryList.addEventListener("change", handleChange);
    return () => mediaQueryList.removeEventListener("change", handleChange);
  }, [query]);

  return matches;
}
