# Spec: visual da interface (frontend)

- Data: 2026-12-05
- Autor: @NEZIO1
- Status: decidido

Complementa `docs/specs/2026-12-05-chatbot-diarios-design.md` e `frontend/CLAUDE.md`. As duas decisões de visual reservadas pelo guia do front (`frontend/CLAUDE.md`, "Para o @NEZIO1") ficam registradas aqui.

## Direção geral

Produto sério, não brincalhão: pouca cor (um único acento), tipografia como protagonista, sem elementos decorativos. Referência de tom: Linear, Vercel, Claude.ai — não um portal `.gov.br` tradicional, mas também não um clone genérico de chat.

Decisão sobre animação: **sucinto, sem fundo animado ou decoração**. Movimento só onde é funcional:
- texto do assistente chegando token a token (streaming, já inerente ao produto);
- o painel de citação (`Sheet`) deslizando ao abrir/fechar;
- o ponto do status de ferramenta ("Buscando trechos...") pulsando.

Tudo respeita `prefers-reduced-motion`, como já pede o `frontend/CLAUDE.md`.

## Paleta

**Atualização:** a paleta "Híbrido (índigo suave)" abaixo foi a escolha original desta spec, mas o @NEZIO1 optou depois por um visual "Sala de Situação" — uma única paleta escura fixa, sem light mode nem `prefers-color-scheme`. Os valores atuais estão em `frontend/app/globals.css`; a tabela abaixo fica como registro histórico da decisão original.

Paleta "Híbrido (índigo suave)": neutros com uma leve mistura de azul (não é zinc puro) e um único acento índigo. Dark mode via `prefers-color-scheme`, mesma estrutura de tokens do shadcn/ui.

| Token | Claro | Escuro |
|---|---|---|
| `background` | `#ffffff` | `#0b0b10` |
| `surface` (cards, header, composer) | `#f8f8fb` | `#16161d` |
| `border` | `#e5e4ea` | `#28282f` |
| `text` | `#19191f` | `#f2f2f5` |
| `muted` (texto secundário) | `#6b6b76` | `#9d9da8` |
| `accent` (botões, links, citação, foco) | `#5b5fc7` | `#8488e0` |
| `accent-foreground` (texto em cima do acento) | `#ffffff` | `#0b0b10` |
| `destructive` | padrão do shadcn/ui (vermelho) | padrão do shadcn/ui |

Não existe uma segunda cor de destaque. O trecho do diário citado (painel lateral) se diferencia por tipografia (itálico, recuo tipo blockquote com borda esquerda na cor do acento), não por cor própria.

## Layout da tela de chat (F3)

- Coluna única de chat, largura máxima por volta de `42rem` (`max-w-2xl`), centralizada.
- Cabeçalho fixo: nome do produto + badge discreto com a cobertura de dados (cidades e data do último diário, de `GET /v1/cidades`).
- Aviso fixo (ou alerta discreto do shadcn) dizendo que as respostas vêm dos diários de Contagem e Betim e que não se deve digitar dado pessoal.
- Mensagens do assistente: texto solto, sem fundo de bolha, markdown via `react-markdown` (ver regras de segurança em `frontend/CLAUDE.md`, seção "Texto do modelo"). Mensagens do usuário: bolha discreta alinhada à direita (`rounded-2xl`, fundo `surface`).
- Status de ferramenta (`tool_call`) como uma linha pequena acima da resposta, com um ponto pulsando, que some quando o primeiro `token` chega.
- Citações `[n]`: viram um botão/pill pequeno (cor do acento) assim que o evento `citation` correspondente chega. Clicar abre o painel lateral (`Sheet` do shadcn/ui, lado direito) com o trecho, cidade, data e link para o PDF oficial (abre em nova aba, `rel="noopener noreferrer"`).
- Feedback (👍/👎, ícones `lucide-react`) discreto, abaixo de cada resposta do assistente.
- Estado vazio (antes da primeira pergunta): um cabeçalho curto + 2-3 chips clicáveis com perguntas de exemplo (as mesmas da spec principal, seção 1), para o visitante não precisar pensar o que perguntar.
- Responsivo a partir de 360px (celular); painel de citação vira tela cheia em telas estreitas — continua abrindo sempre, nunca some (regra do `frontend/CLAUDE.md`: toda citação abre o trecho).

## Onde fica o id da conversa

Na **URL** (ex: `/c/[id]`), não em `sessionStorage`. Motivos:
- Sobrevive a recarregar a página ou fechar e reabrir o navegador.
- Como não existe endpoint que liste conversas (`frontend/CLAUDE.md`, seção "Conversas e cidades"), o id já funciona como um link secreto — a URL é o lugar natural pra isso.
- Mais simples de implementar com rotas dinâmicas do próprio Next (`app/c/[id]/page.tsx`), sem precisar sincronizar estado de `sessionStorage` com navegação.

A conversa só é criada na primeira pergunta, não ao abrir a página: `/` mostra o estado vazio com as perguntas de exemplo; no primeiro envio, a tela faz `POST /api/conversas`, redireciona para `/c/{id}` e manda a pergunta. Criar ao abrir gastaria o limite de 10 conversas novas por minuto (compartilhado por todos os visitantes, mesma chave `web`) com qualquer visita, inclusive robô de busca, e deixaria conversa vazia no banco.
