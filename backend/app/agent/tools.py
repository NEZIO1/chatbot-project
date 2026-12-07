"""The three tools of the agent (spec, section 7) and the function that runs them.

What the model sees of each tool is in `TOOL_SPECS`: a name, a description and a JSON Schema made
from the Pydantic argument models below. `executar_ferramenta` validates what the model sent, runs
the query (written by us, in `app/db/busca.py`) and returns a dict that goes back to the model as
JSON. The rules every result follows:

- The model never sees a chunk id. A chunk becomes `fonte: n` through `Fontes`, and the model cites
  it as `[n]`.
- Everything is JSON: dates are ISO strings ("2026-11-25"). Money is a string with two decimals
  ("1234567.89"), not a number, so no float rounding reaches the model (and a sum of cents stays
  exact). A value the gazette does not state is `null`.
- Never SQL, never a stack trace, never an id.

A wrong call is a normal event, not an exception: the model sent a value out of the enum, a limit
of 50, or a tool that does not exist. `executar_ferramenta` returns `{"erro": "<reason>"}` in
Portuguese, and the model fixes the call in the next round. Errors of the database (and of the
embedding provider) are not the model's fault and propagate: the loop turns them into an error of
the whole answer.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy.orm import Session

from app.agent.fontes import Fontes
from app.api.cidades import CIDADES, nome_da_cidade
from app.db import busca
from app.ingest.embeddings import Embedder
from app.ingest.extraction import Modalidade
from app.llm.base import ToolSpec

# The city names the model can choose from. Must be the names in `CIDADES` (a test checks it).
CidadeNome = Literal["Contagem", "Betim"]
OrdenarPor = Literal["data_desc", "data_asc", "valor_desc", "valor_asc"]

_IBGE_POR_NOME = {info.nome: ibge for ibge, info in CIDADES.items()}


def _periodo_valido(desde: date | None, ate: date | None) -> None:
    if desde is not None and ate is not None and desde > ate:
        raise ValueError("`desde` não pode ser depois de `ate`")


class _Args(BaseModel):
    # forbid: an argument the tool does not have is a mistake the model should hear about, not
    # something to ignore silently (it may think it filtered by something it did not).
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="after")
    @classmethod
    def _sem_caractere_nulo(cls, valor: Any) -> Any:
        # Postgres cannot store a NUL in text, and the driver raises a database error for it. The
        # model can be tricked into sending one by the text of a gazette, so reject it here.
        if isinstance(valor, str) and "\x00" in valor:
            raise ValueError("o texto não pode conter o caractere nulo")
        return valor


class BuscarTrechosArgs(_Args):
    consulta: str = Field(
        min_length=1,
        max_length=500,
        description=(
            "Palavras-chave do assunto, em português e com acentos (por exemplo: "
            "'merenda escolar', 'pavimentação asfáltica'). Não copie a pergunta inteira: use os "
            "termos que devem aparecer no diário."
        ),
    )
    cidade: CidadeNome | None = Field(
        default=None, description="Restringe a busca a uma cidade. Omita para buscar nas duas."
    )
    desde: date | None = Field(
        default=None,
        description="Só diários publicados a partir desta data, inclusive (AAAA-MM-DD).",
    )
    ate: date | None = Field(
        default=None,
        description="Só diários publicados até esta data, inclusive (AAAA-MM-DD).",
    )

    @model_validator(mode="after")
    def _validar_periodo(self) -> "BuscarTrechosArgs":
        _periodo_valido(self.desde, self.ate)
        return self


class ConsultarLicitacoesArgs(_Args):
    cidade: CidadeNome | None = Field(
        default=None, description="Só licitações desta cidade. Omita para as duas."
    )
    modalidade: Modalidade | None = Field(
        default=None,
        description=(
            "Só esta modalidade: pregao, concorrencia, tomada_de_precos, dispensa, inexigibilidade "
            "ou outra (qualquer modalidade que não seja uma das cinco primeiras)."
        ),
    )
    desde: date | None = Field(
        default=None,
        description=(
            "Só licitações de diários publicados a partir desta data, inclusive (AAAA-MM-DD)."
        ),
    )
    ate: date | None = Field(
        default=None,
        description="Só licitações de diários publicados até esta data, inclusive (AAAA-MM-DD).",
    )
    texto_objeto: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description=(
            "Palavras do objeto da licitação, isto é, o que foi comprado ou contratado. Todas as "
            "palavras precisam aparecer no objeto, então use poucas e específicas "
            "(por exemplo: 'merenda', 'pavimentação')."
        ),
    )
    ordenar_por: OrdenarPor = Field(
        default="data_desc",
        description=(
            "Ordem das linhas: data_desc (mais recentes primeiro, padrão), data_asc (mais antigas "
            "primeiro), valor_desc (maiores valores primeiro) ou valor_asc (menores primeiro). "
            "Nas ordens por valor, as licitações sem valor ficam por último."
        ),
    )
    limite: int = Field(
        default=10,
        ge=1,
        le=20,
        description=(
            "Quantas linhas devolver, de 1 a 20. O resumo cobre todas as licitações do filtro."
        ),
    )

    @model_validator(mode="after")
    def _validar_periodo(self) -> "ConsultarLicitacoesArgs":
        _periodo_valido(self.desde, self.ate)
        return self


class LerTrechoArgs(_Args):
    fonte: int = Field(
        ge=1,
        description="Número `fonte` de um trecho ou de uma licitação já devolvido nesta pergunta.",
    )


# --- JSON Schema for the model ---------------------------------------------------------------


def _simplificar(no: Any, defs: dict[str, Any]) -> Any:
    """Makes the schema Pydantic generates easy for a model (and for any provider) to read.

    - `$ref` is replaced by the definition it points to, so an enum shows its values in place;
    - an optional field `anyOf: [X, null]` becomes `X`: not being in `required` already says it is
      optional, and "null" as a value only confuses the model;
    - `title`, `default: null` and `additionalProperties` go away (noise; the server still rejects
      unknown arguments).
    """
    if isinstance(no, list):
        return [_simplificar(item, defs) for item in no]
    if not isinstance(no, dict):
        return no
    if "$ref" in no:
        definicao = defs[no["$ref"].removeprefix("#/$defs/")]
        resto = {chave: valor for chave, valor in no.items() if chave != "$ref"}
        return _simplificar({**definicao, **resto}, defs)
    if "anyOf" in no:
        opcoes = [opcao for opcao in no["anyOf"] if opcao != {"type": "null"}]
        if len(opcoes) == 1:
            resto = {chave: valor for chave, valor in no.items() if chave != "anyOf"}
            return _simplificar({**opcoes[0], **resto}, defs)
    limpo: dict[str, Any] = {}
    for chave, valor in no.items():
        if chave in ("title", "additionalProperties") or (chave == "default" and valor is None):
            continue
        if chave == "properties":  # the keys here are argument names, not schema keywords
            limpo[chave] = {nome: _simplificar(sub, defs) for nome, sub in valor.items()}
        else:
            limpo[chave] = _simplificar(valor, defs)
    return limpo


def _esquema(modelo: type[BaseModel]) -> dict[str, Any]:
    bruto = modelo.model_json_schema()
    defs = bruto.pop("$defs", {})
    return _simplificar(bruto, defs)


# --- what each tool returns ------------------------------------------------------------------


def _dinheiro(valor: Decimal | None) -> str | None:
    """Money as text with two decimals ("1234.50"); None stays None (the value is unknown)."""
    return None if valor is None else format(valor.quantize(Decimal("0.01")), "f")


def _trecho_para_o_modelo(trecho: busca.Trecho, fontes: Fontes) -> dict[str, Any]:
    cidade = nome_da_cidade(trecho.cidade_ibge)
    n = fontes.registrar(trecho.id, cidade=cidade, data=trecho.data, url_pdf=trecho.url_pdf)
    return {"fonte": n, "cidade": cidade, "data": trecho.data.isoformat(), "texto": trecho.texto}


def _buscar_trechos(
    args: BuscarTrechosArgs, *, session: Session, embedder: Embedder, fontes: Fontes
) -> dict[str, Any]:
    vetor = embedder.embed_query(args.consulta)
    trechos = busca.buscar_hibrido(
        session,
        args.consulta,
        vetor,
        cidade_ibge=_IBGE_POR_NOME[args.cidade] if args.cidade else None,
        desde=args.desde,
        ate=args.ate,
    )
    return {"trechos": [_trecho_para_o_modelo(trecho, fontes) for trecho in trechos]}


def _consultar_licitacoes(
    args: ConsultarLicitacoesArgs, *, session: Session, embedder: Embedder, fontes: Fontes
) -> dict[str, Any]:
    linhas, resumo = busca.consultar_licitacoes(
        session,
        cidade_ibge=_IBGE_POR_NOME[args.cidade] if args.cidade else None,
        modalidade=args.modalidade.value if args.modalidade else None,
        desde=args.desde,
        ate=args.ate,
        texto_objeto=args.texto_objeto,
        ordenar_por=args.ordenar_por,
        limite=args.limite,
    )
    licitacoes = []
    for linha in linhas:
        cidade = nome_da_cidade(linha.cidade_ibge)
        n = fontes.registrar(linha.chunk_id, cidade=cidade, data=linha.data, url_pdf=linha.url_pdf)
        licitacoes.append(
            {
                "fonte": n,
                "cidade": cidade,
                "data": linha.data.isoformat(),
                "modalidade": linha.modalidade,
                "numero": linha.numero,
                "objeto": linha.objeto,
                "valor": _dinheiro(linha.valor),
            }
        )
    return {
        "resumo": {
            "total": resumo.total,
            "com_valor": resumo.com_valor,
            "soma_valor": _dinheiro(resumo.soma_valor),
            "maior_valor": _dinheiro(resumo.maior_valor),
            "menor_valor": _dinheiro(resumo.menor_valor),
        },
        "licitacoes": licitacoes,
    }


def _ler_trecho(
    args: LerTrechoArgs, *, session: Session, embedder: Embedder, fontes: Fontes
) -> dict[str, Any]:
    fonte = fontes.get(args.fonte)
    if fonte is None:
        if len(fontes) == 0:
            return {
                "erro": "Ainda não há fontes nesta pergunta. Use buscar_trechos ou "
                "consultar_licitacoes antes e leia o trecho pelo número `fonte` que elas devolvem."
            }
        return {
            "erro": f"A fonte {args.fonte} não existe nesta pergunta. "
            f"As fontes disponíveis vão de 1 a {len(fontes)}."
        }
    achado = busca.buscar_trecho_com_vizinhos(session, fonte.trecho_id)
    if achado is None:
        return {"erro": f"O trecho da fonte {args.fonte} não está mais disponível."}
    resultado = _trecho_para_o_modelo(achado.trecho, fontes)
    resultado["anterior"] = (
        _trecho_para_o_modelo(achado.anterior, fontes) if achado.anterior else None
    )
    resultado["proximo"] = _trecho_para_o_modelo(achado.proximo, fontes) if achado.proximo else None
    return resultado


# --- registry and entry point ----------------------------------------------------------------


@dataclass(frozen=True)
class _Ferramenta:
    nome: str
    modelo: type[_Args]
    executar: Callable[..., dict[str, Any]]
    descricao: str  # what the model reads to decide when to call it


_FERRAMENTAS: dict[str, _Ferramenta] = {
    f.nome: f
    for f in (
        _Ferramenta(
            nome="buscar_trechos",
            modelo=BuscarTrechosArgs,
            executar=_buscar_trechos,
            descricao=(
                "Busca trechos dos diários oficiais de Contagem e Betim por assunto (por palavras "
                "e por significado). Use para perguntas abertas sobre o que os diários dizem: "
                "decretos, nomeações, contratos, obras, editais. Devolve até 8 trechos; cada um "
                "traz `fonte` (o número para citar como [n]), cidade, data do diário e texto. Para "
                "lista, contagem ou total de licitações, use consultar_licitacoes. Os diários "
                "começam em setembro de 2026."
            ),
        ),
        _Ferramenta(
            nome="consultar_licitacoes",
            modelo=ConsultarLicitacoesArgs,
            executar=_consultar_licitacoes,
            descricao=(
                "Lista e totaliza as licitações (pregão, concorrência, dispensa etc.) extraídas "
                "dos diários, com filtros. Use para perguntas de lista, contagem, valor ou "
                "comparação. Devolve `licitacoes` (cada linha com `fonte`, para citar como [n]) e "
                "`resumo`, que cobre TODAS as licitações que passam nos filtros, não só as linhas "
                "devolvidas: responda total e contagem com o `resumo`, nunca somando linhas. "
                "Valores em reais, como texto com duas casas decimais (ex.: '1234.50'). `valor` "
                "nulo quer dizer que o diário não informa o valor; `soma_valor`, `maior_valor` e "
                "`menor_valor` consideram só as `com_valor` licitações que têm valor."
            ),
        ),
        _Ferramenta(
            nome="ler_trecho",
            modelo=LerTrechoArgs,
            executar=_ler_trecho,
            descricao=(
                "Lê um trecho já encontrado, pelo número `fonte`, junto com o trecho anterior e o "
                "seguinte do mesmo diário. Use para conferir o contexto antes de afirmar algo, "
                "principalmente quando o trecho parece cortado ou a licitação veio sem detalhes. "
                "Os vizinhos também têm número de `fonte` e podem ser citados."
            ),
        ),
    )
}

TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(name=f.nome, description=f.descricao, parameters=_esquema(f.modelo))
    for f in _FERRAMENTAS.values()
]

_PT = {
    "missing": "é obrigatório",
    "string_type": "deve ser um texto",
    "int_parsing": "deve ser um número inteiro",
    "int_type": "deve ser um número inteiro",
    "int_from_float": "deve ser um número inteiro",
}
_DATA_INVALIDA = {
    "date_parsing",
    "date_from_datetime_parsing",
    "date_from_datetime_inexact",
    "date_type",
}


def _descrever_erro(erro: Any) -> str:
    """One validation problem, in Portuguese, naming the argument and what is accepted."""
    campo = ".".join(str(parte) for parte in erro["loc"])
    tipo = erro["type"]
    ctx = erro.get("ctx") or {}
    if tipo == "extra_forbidden":
        return f"o argumento `{campo}` não existe nesta ferramenta"
    if tipo in ("literal_error", "enum"):
        aceitos = ctx["expected"].replace(" or ", " ou ")
        return f"`{campo}` deve ser um destes valores: {aceitos}"
    if tipo == "string_too_short":
        return f"`{campo}` não pode ficar vazio"
    if tipo == "string_too_long":
        return f"`{campo}` deve ter no máximo {ctx['max_length']} caracteres"
    if tipo == "greater_than_equal":
        return f"`{campo}` deve ser no mínimo {ctx['ge']}"
    if tipo == "less_than_equal":
        return f"`{campo}` deve ser no máximo {ctx['le']}"
    if tipo in _DATA_INVALIDA:
        return f"`{campo}` deve ser uma data no formato AAAA-MM-DD"
    if tipo == "value_error":
        # A check of the model as a whole (the period) has no field; one of a field names it.
        motivo = str(ctx["error"])
        return f"`{campo}`: {motivo}" if campo else motivo
    if tipo in ("model_type", "dict_type"):
        return "os argumentos devem ser um objeto JSON"
    if tipo in _PT:
        return f"`{campo}` {_PT[tipo]}"
    return f"`{campo}` tem um valor inválido"


def _mensagem_de_validacao(exc: ValidationError, modelo: type[BaseModel]) -> str:
    problemas = "; ".join(_descrever_erro(erro) for erro in exc.errors())
    validos = ", ".join(modelo.model_fields)
    return f"Argumentos inválidos: {problemas}. Argumentos desta ferramenta: {validos}."


def executar_ferramenta(
    nome: str,
    args: dict[str, Any],
    *,
    session: Session,
    embedder: Embedder,
    fontes: Fontes,
) -> dict[str, Any]:
    """Runs the tool `nome` with the arguments the model sent and returns its result.

    Synchronous (the database driver and the embedder are): the loop calls it in a thread pool.
    `fontes` is the registry of the current question; every chunk in the result is registered there.
    An unknown tool or invalid arguments return `{"erro": "..."}` and never raise; database and
    embedding-provider errors propagate.
    """
    ferramenta = _FERRAMENTAS.get(nome)
    if ferramenta is None:
        nomes = ", ".join(_FERRAMENTAS)
        return {"erro": f"Ferramenta desconhecida: {nome[:60]!r}. Use uma destas: {nomes}."}
    try:
        validados = ferramenta.modelo.model_validate(args)
    except ValidationError as exc:
        return {"erro": _mensagem_de_validacao(exc, ferramenta.modelo)}
    return ferramenta.executar(validados, session=session, embedder=embedder, fontes=fontes)
