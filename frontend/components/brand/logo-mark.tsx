import type { SVGProps } from "react";

/**
 * Marca "Serra de prompts": dois picos com o traço do ">" do prompt, o "_"
 * como base com a ponta de um balão de fala, e o sol. Uma cor só: herda
 * `currentColor`, então a cor vem da classe (ex.: `text-primary`).
 */
export function LogoMark({ title, ...props }: SVGProps<SVGSVGElement> & { title?: string }) {
  return (
    <svg
      viewBox="0 0 64 64"
      fill="currentColor"
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      {...props}
    >
      {title ? <title>{title}</title> : null}
      <path
        fillRule="evenodd"
        d="M57.8 10.7 L57.0 9.0 L55.5 7.7 L53.7 7.0 L51.7 7.2 L50.0 8.0 L48.7 9.5 L48.0 11.3 L48.2 13.3 L49.0 15.0 L50.5 16.3 L52.3 17.0 L54.3 16.8 L56.0 16.0 L57.3 14.5 L58.0 12.7 Z M41.0 15.5 L20.8 41.6 L27.2 46.4 L41.0 28.5 L54.8 46.4 L61.2 41.6 Z M7.0 46.6 L19.0 33.0 L21.7 36.1 L26.7 29.7 L19.0 21.0 L1.0 41.4 Z M37.0 41.4 L35.6 39.8 L30.6 46.2 L31.0 46.6 Z M58.2 54.5 L59.7 52.8 L59.9 50.6 L58.6 48.7 L56.5 48.0 L7.0 48.0 L5.7 48.5 L4.7 49.4 L4.0 51.5 L4.7 53.6 L6.2 54.7 L11.3 55.0 L9.0 62.0 L20.7 55.0 L56.5 55.0 Z"
      />
    </svg>
  );
}
