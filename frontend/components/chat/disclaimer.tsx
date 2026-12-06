import { Alert, AlertDescription } from "@/components/ui/alert";

/**
 * Fixed warning required on screen (`frontend/CLAUDE.md`, "Interface"):
 * answers come from the Contagem/Betim gazettes and the visitor shouldn't
 * type personal data. Shown above the composer on both the empty state and
 * an open conversation.
 */
export function Disclaimer() {
  return (
    <Alert className="text-xs sm:text-sm">
      <AlertDescription>
        As respostas vêm dos Diários Oficiais de Contagem e Betim (MG) e podem conter erros. Não
        digite dados pessoais.
      </AlertDescription>
    </Alert>
  );
}
