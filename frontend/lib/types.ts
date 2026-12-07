import type { components } from "./api-types";

/**
 * Re-exports the contract's schemas under short names, so components don't
 * reach into `components["schemas"][...]` everywhere. These are the types
 * `openapi-typescript` generated from `contracts/openapi.yaml` — never
 * hand-write a type the contract already defines (`frontend/CLAUDE.md`).
 */
export type Problema = components["schemas"]["Problema"];
export type Mensagem = components["schemas"]["Mensagem"];
export type Conversa = components["schemas"]["Conversa"];
export type ConversaResumo = components["schemas"]["ConversaResumo"];
export type Cidade = components["schemas"]["Cidade"];
export type NovaMensagem = components["schemas"]["NovaMensagem"];
export type Citacao = components["schemas"]["Citacao"];
export type Trecho = components["schemas"]["Trecho"];
export type Feedback = components["schemas"]["Feedback"];
