"""Geração do primeiro currículo: o que vai para o modelo e o que volta dele.

Tudo aqui é função pura, sem banco e sem rede, para poder ser testado
isoladamente. O acesso ao banco, o job e as rotas ficam em main.py.

Documentos de referência, na raiz do repositório:
- escopo-curriculo.md (seções 1 a 10, com as decisões de 04/12/2026 no fim);
- prompt-curriculo.md (texto do prompt, versão curriculo-v1).

PRIVACIDADE: DUAS BARREIRAS, NESTA ORDEM (escopo, seção 10.2)
1. montar_contexto só aceita as respostas do questionário cujos ids estão em
   IDS_QUESTIONARIO_PERMITIDOS. Renda (q7), necessidade de trabalhar (q8),
   capacidade de pagar (q9), medo (q21) e qualquer resposta de módulo nunca
   entram no contexto. q7, q8 e q9 são lidas só para calcular as marcas
   priorizarGratuito e urgenciaRenda, que não carregam o valor de origem.
2. conferir_resultado descarta todo item que cite em `origem` um id fora de
   ORIGENS_PERMITIDAS, ou um id que o aluno não respondeu.

A primeira barreira é a que protege: o que não chega ao prompt não tem como
vazar. A segunda é rede de segurança e sozinha não bastaria, porque ela pega
a citação de um dado proibido, não o dado aparecendo no texto.

A LISTA É FECHADA E POSITIVA. A pergunta é sempre "está na lista de
permitidos?", nunca "está na lista de proibidos?". Uma pergunta nova que
alguém acrescentar ao questionário fica de fora até ser posta aqui, em vez
de passar por não constar de uma lista de exceções.
"""
import logging
import re
from collections import Counter
from typing import Optional

logger = logging.getLogger("curriculo")

VERSAO_PROMPT_CURRICULO = "curriculo-v1"

# ── Perguntas da conversa ─────────────────────────────────────────────────────
# Fonte única: o front busca daqui (GET /api/curriculo/conversa), e o prompt
# usa o enunciado curto de cada uma. O texto não assume gênero.
# Exemplos sem igreja nem grupo de jovens (decisão 8 de 04/12/2026): crença
# religiosa é dado que o sistema não quer perto do currículo, e sugerir a
# igreja como exemplo convidaria o aluno a escrevê-la.
PERGUNTAS_CONVERSA = [
    {"id": "c0", "tipo": "area", "curto": "confirmação da área",
     "texto": "Vamos montar pensando em: {area}. Está certo?",
     "exemplos": []},
    {"id": "c1", "tipo": "texto", "curto": "o que faz para ajudar em casa",
     "texto": "O que você faz para ajudar em casa?",
     "exemplos": ["cuidar de irmão ou avó", "ajudar no comércio da família", "fazer as compras"]},
    {"id": "c2", "tipo": "texto", "curto": "bico, venda ou serviço",
     "texto": "Já fez bico, venda ou algum serviço?",
     "exemplos": ["vender doce ou geladinho", "ajudar no salão", "fazer entrega", "faxina"]},
    {"id": "c3", "tipo": "texto", "curto": "para que as pessoas procuram o aluno",
     "texto": "As pessoas te procuram para quê?",
     "exemplos": ["consertar celular", "formatar computador", "explicar matéria", "editar vídeo"]},
    {"id": "c4", "tipo": "texto", "curto": "grupos de que participa e o que faz neles",
     "texto": "Você participa de algum grupo? Time, grêmio, projeto, clã em jogo. O que você faz lá?",
     "exemplos": ["organizar rifa do time", "liderar clã", "ajudar no projeto do bairro", "grupo da comunidade"]},
    {"id": "c5", "tipo": "texto", "curto": "dinheiro e atendimento",
     "texto": "Já lidou com dinheiro ou atendeu pessoas?",
     "exemplos": ["mexer no caixa", "anotar fiado", "atender no balcão", "responder cliente no WhatsApp"]},
    {"id": "c6", "tipo": "texto", "curto": "algo que organizou ou liderou",
     "texto": "Já organizou ou liderou alguma coisa?",
     "exemplos": ["festa", "campeonato", "vaquinha", "trabalho em grupo"]},
    {"id": "c7", "tipo": "texto", "curto": "o que aprendeu por conta própria",
     "texto": "O que você aprendeu por conta própria?",
     "exemplos": ["curso online", "YouTube", "Excel", "idioma"]},
    {"id": "c8", "tipo": "texto", "curto": "ferramentas que sabe usar",
     "texto": "Que ferramentas você sabe usar?",
     "exemplos": ["Canva", "CapCut", "Excel", "maquininha de cartão", "ferramenta de oficina"]},
    {"id": "c9", "tipo": "texto", "curto": "destaque na escola",
     "texto": "Na escola, teve algum destaque?",
     "exemplos": ["monitoria", "olimpíada", "feira de ciências"]},
    {"id": "c10", "tipo": "texto", "curto": "horário disponível",
     "texto": "Em que horário você teria disponibilidade?",
     "exemplos": ["manhã", "tarde", "noite", "fim de semana"]},
]
IDS_CONVERSA = tuple(p["id"] for p in PERGUNTAS_CONVERSA)
_CURTO_CONVERSA = {p["id"]: p["curto"] for p in PERGUNTAS_CONVERSA}

# Tamanho máximo de cada resposta da conversa, em caracteres. Cabe um
# parágrafo generoso; acima disso é colagem, não resposta.
MAX_CARACTERES_RESPOSTA = 800
RESPOSTA_AREA_CONFIRMADA = "sim"

# ── Lista fechada do questionário ─────────────────────────────────────────────
# Ids das perguntas do teste inicial (como gravados em respostas_teste) que
# podem entrar no contexto e ser citados em `origem`. É a lista da seção 5.2
# do escopo, menos renda (7) e necessidade de trabalhar (8), que viram marcas.
# Idade (2) fica de fora: o prompt proíbe escrevê-la, então ela não é enviada.
IDS_QUESTIONARIO_PERMITIDOS = ("1", "3", "4", "11", "12", "14", "19", "20")
# Lidas SÓ para calcular as marcas. Nunca entram no contexto nem em `origem`.
IDS_QUESTIONARIO_SO_MARCAS = ("7", "8", "9")
# Perguntas cujo texto livre pode entrar no contexto (seção 5.2: a 20 não
# tem texto livre). Das outras, só a opção escolhida entra.
IDS_COM_TEXTO_LIVRE = ("14", "19")

# Enunciado curto de cada pergunta permitida, para o modelo saber do que o
# aluno está falando. q1 e q3 aparecem como nome e cidade.
_CURTO_QUESTIONARIO = {
    "4": "situação escolar",
    "11": "deslocamento para estudar",
    "12": "em quanto tempo quer trabalhar na área",
    "14": "curso ou área que está pesquisando",
    "19": "experiência de trabalho, estágio ou bico",
    "20": "aprendizado por conta própria",
}

ORIGENS_PERMITIDAS = frozenset(IDS_CONVERSA) | frozenset(f"q{i}" for i in IDS_QUESTIONARIO_PERMITIDOS)
_FORMATO_ORIGEM = re.compile(r"^(c(10|[0-9])|q(2[0-2]|1[0-9]|[1-9]))$")

# ── Marcas derivadas ──────────────────────────────────────────────────────────
# Opções que contam como folga em cada pergunta (letras gravadas em
# respostas_teste.valor). priorizarGratuito liga se QUALQUER uma das três
# apontar aperto e só desliga com as três na folga. Resposta ausente, "prefiro
# não informar" ou letra desconhecida contam como aperto (decisão 1 de
# 04/12/2026): na dúvida, curso gratuito nunca prejudica ninguém.
#   q7 renda:  D acima de R$ 6.000
#   q8 trabalho: D família consegue manter enquanto estuda
#   q9 mensalidade: C até R$ 800/mês, D acima de R$ 800/mês
FOLGA_POR_PERGUNTA = {"7": frozenset("D"), "8": frozenset("D"), "9": frozenset("CD")}
URGENCIA_POR_Q8 = {"A": "alta", "B": "media", "C": "media", "D": "baixa"}
URGENCIA_PADRAO = "media"

# ── Cardinalidade (seção 10.5) ────────────────────────────────────────────────
LIMITES = {
    "experiencias": (0, 6),
    "habilidades": (0, 10),
    "formacao": (1, 3),
    "cursosLivres": (0, 6),
    "lacunas": (2, 4),
    "caminho": (2, 5),
}
CUSTOS_ACEITOS = ("gratuito", "pago")
MAX_CARACTERES_CAMPO = 500
MAX_COMPETENCIAS = 6


def _texto_limpo(valor, limite: int) -> str:
    """Junta espaços e quebras de linha num espaço só e corta no limite.

    Quebra de linha dentro da resposta do aluno poderia imitar uma linha nova
    do prompt ("## Formato da resposta"); com um espaço só, cada resposta fica
    numa linha.
    """
    if not isinstance(valor, str):
        return ""
    return " ".join(valor.split())[:limite]


# ══════════════════════════════════════════════════════════════════════════════
# Entrada
# ══════════════════════════════════════════════════════════════════════════════

def validar_respostas_conversa(bruto, areas_secundarias: list) -> tuple:
    """Confere o que o front mandou. Devolve (respostas, area_escolhida) ou levanta ValueError.

    respostas: {cN: texto} só com as perguntas respondidas; pergunta pulada
    (ausente ou vazia) fica de fora.
    area_escolhida: None quando c0 é "sim"; senão, o nome exato da área
    secundária do plano que o aluno escolheu.
    """
    if not isinstance(bruto, dict):
        raise ValueError("respostas precisa ser um objeto {pergunta: texto}")
    respostas = {}
    for chave, valor in bruto.items():
        if chave not in IDS_CONVERSA:
            raise ValueError(f"pergunta desconhecida: {str(chave)[:20]}")
        if valor is None:
            continue
        if not isinstance(valor, str):
            raise ValueError(f"a resposta de {chave} precisa ser texto")
        texto = _texto_limpo(valor, MAX_CARACTERES_RESPOSTA)
        if texto:
            respostas[chave] = texto
    c0 = respostas.get("c0")
    if not c0:
        raise ValueError("a confirmação da área (c0) é obrigatória")
    if c0.casefold() == RESPOSTA_AREA_CONFIRMADA:
        respostas["c0"] = RESPOSTA_AREA_CONFIRMADA
        return respostas, None
    for area in areas_secundarias:
        if isinstance(area, str) and area.strip() and c0.casefold() == area.strip().casefold():
            respostas["c0"] = area.strip()
            return respostas, area.strip()
    raise ValueError("c0 precisa ser \"sim\" ou uma das áreas secundárias do plano")


def nomes_areas_secundarias(plano: dict) -> list:
    nomes = []
    for area in (plano or {}).get("areasSecundarias") or []:
        nome = area.get("nome") if isinstance(area, dict) else area
        if isinstance(nome, str) and nome.strip():
            nomes.append(nome.strip()[:120])
    return nomes


def area_principal_do_plano(plano: dict) -> Optional[str]:
    area = (plano or {}).get("areaPrincipal") if isinstance(plano, dict) else None
    if isinstance(area, str) and area.strip():
        return area.strip()[:120]
    return None


def _valor(respostas_teste: dict, pid: str) -> str:
    r = respostas_teste.get(pid)
    if isinstance(r, dict):
        return str(r.get("valor") or "").strip()
    return ""


def calcular_marcas(respostas_teste: dict) -> dict:
    """priorizarGratuito e urgenciaRenda a partir de q7, q8 e q9. Só as marcas saem daqui."""
    folga_nas_tres = all(
        _valor(respostas_teste, pid).upper() in folga
        for pid, folga in FOLGA_POR_PERGUNTA.items()
    )
    urgencia = URGENCIA_POR_Q8.get(_valor(respostas_teste, "8").upper(), URGENCIA_PADRAO)
    return {"priorizarGratuito": not folga_nas_tres, "urgenciaRenda": urgencia}


def montar_contexto(respostas_teste: dict, perguntas_teste: list, nome_cadastro: str,
                    cidade: Optional[str], area: str) -> dict:
    """Contexto do questionário que vai para o prompt e fica em curriculos.contexto.

    respostas_teste: {pergunta_id: {"valor", "textoLivre"}}. Mesmo que chegue
    aqui alguma resposta fora da lista (quem chamou deveria ter filtrado na
    consulta), ela é ignorada: este filtro é a barreira 1 dentro do código.
    O texto da conversa NÃO entra aqui (decisão 4): fica só em
    curriculos.respostas, que é a única coluna que a limpeza precisa apagar.
    """
    perguntas = {str(p["id"]): p for p in perguntas_teste}
    questionario = {}
    for pid in IDS_QUESTIONARIO_PERMITIDOS:
        if pid in ("1", "3"):
            continue  # viram nome e cidade, logo abaixo
        r = respostas_teste.get(pid)
        if not isinstance(r, dict):
            continue
        letra = str(r.get("valor") or "").strip()
        pergunta = perguntas.get(pid) or {}
        opcao = next((o for o in pergunta.get("opcoes") or [] if o.get("letra") == letra), None)
        texto = opcao["texto"] if opcao else _texto_limpo(letra, MAX_CARACTERES_CAMPO)
        if pid in IDS_COM_TEXTO_LIVRE:
            livre = _texto_limpo(r.get("textoLivre"), MAX_CARACTERES_RESPOSTA)
            if livre:
                texto = f"{texto}. {livre}" if texto else livre
        if texto:
            questionario[f"q{pid}"] = texto

    nome = _texto_limpo(_valor(respostas_teste, "1"), 60) or _texto_limpo(
        (nome_cadastro or "").split(" ")[0] if nome_cadastro else "", 60)
    return {
        "nome": nome,
        "cidade": _texto_limpo(cidade or "", 100) or None,
        "areaPrincipal": area,
        **calcular_marcas(respostas_teste),
        "questionario": questionario,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Prompt (prompt-curriculo.md, seções 3 e 4, sem alteração de texto)
# ══════════════════════════════════════════════════════════════════════════════

BLOCO_INSTRUCOES = """Você está escrevendo o PRIMEIRO currículo profissional de um estudante
brasileiro de escola pública que nunca teve emprego com carteira assinada.

Ele tem vivência real: ajuda em casa, faz bico, conserta coisa para os amigos,
organiza grupo, mexe no caixa de um comércio da família. O trabalho aqui é
traduzir essa vivência para a linguagem que o mercado entende, sem inventar
nada e sem inflar nada.

## As três coisas que você devolve

1. O currículo, pronto para o aluno enviar a uma vaga.
2. As lacunas: o que a área dele valoriza e que ele ainda não tem.
3. O caminho: passos curtos e concretos para cobrir essas lacunas.

## Regra número um: não invente

Cada item que você escrever precisa citar, no campo `origem`, pelo menos um
identificador de resposta que o aluno de fato deu. Um item sem origem válida é
descartado pelo sistema antes de chegar ao aluno.

Não deduza, não complete, não suponha. Se o aluno disse que ajuda no caixa, ele
atende cliente e lida com dinheiro; ele NÃO "tem experiência em gestão
financeira". Se ele disse que conserta celular dos amigos, ele faz manutenção
básica; ele NÃO é "técnico em eletrônica".

Um currículo curto e verdadeiro é o resultado certo para quem tem pouca
vivência registrada. Inflar é mentir num documento que o aluno vai mandar para
uma vaga, e quem paga o preço é ele, na entrevista.

## Regra número dois: o que nunca pode aparecer

Nunca escreva, em nenhum campo, em nenhuma forma:

- quanto a família ganha, se o dinheiro é curto, se ele pode ou não pagar um
  curso, ou qualquer referência à situação financeira dele;
- o nome de igreja, templo, denominação ou qualquer instituição religiosa. Se o
  aluno contou que organiza rifa na igreja ou ajuda no grupo de jovens,
  descreva a ATIVIDADE sem a instituição: "organizou rifa para um grupo
  comunitário de cerca de 40 pessoas", "auxilia na coordenação de um grupo de
  jovens da comunidade";
- condição de saúde, limitação física, medo, inseguranca ou dificuldade
  pessoal;
- idade, estado civil, foto, documento ou telefone.

As marcas `priorizarGratuito` e `urgenciaRenda` servem para você ESCOLHER o
caminho, nunca para explicá-lo. Recomende o curso gratuito porque ele é
gratuito e cabe no horário dele, nunca porque "considerando sua situação
financeira".

## Regra número três: duas vozes

O bloco `curriculo` é um documento profissional. Escreva em registro formal,
impessoal, sem "você", com verbos no passado ou presente conforme o caso. É o
texto que um recrutador vai ler.

Os blocos `lacunas` e `caminho` falam COM o aluno. Segunda pessoa, direto,
sem rodeio e sem palavra difícil. É o texto que ele vai ler sozinho, no
celular, sem ninguém para explicar.

Em nenhum dos dois use jargão de RH. Nada de "proatividade", "resiliência",
"mindset", "protagonismo", "soft skills".

## Sobre as lacunas

Nomeie o que falta sem suavizar, e diga por que aquilo importa naquela área
especificamente. "Falta um certificado que comprove o que você já sabe fazer,
porque é por ele que o recrutador filtra currículo de quem não tem
experiência" é útil. "Desenvolver mais suas habilidades" não é.

Não transforme lacuna em defeito de caráter. O que falta é certificado, curso,
prática registrada, portfólio. Não é esforço nem vontade.

## Sobre o caminho

Passos que cabem na vida de quem estuda, pode estar trabalhando, e usa
celular. Cada passo diz o que fazer e quanto tempo leva. Se `priorizarGratuito`
estiver ligado, todo passo com custo precisa ter uma alternativa gratuita ou
sair. Se `urgenciaRenda` for alta, ponha primeiro o que gera renda ou
empregabilidade mais rápido, e deixe o de prazo longo por último.

Prazos em meses contados de hoje, nunca datas fixas."""

BLOCO_FORMATO = """Responda com UM objeto JSON e nada mais. Sem texto antes, sem texto depois, sem
blocos de código.

A forma é exatamente esta:

{
  "versaoPrompt": "curriculo-v1",
  "curriculo": {
    "nome": "<vem do contexto, copie>",
    "cidade": "<vem do contexto, copie>",
    "objetivo": { "texto": "...", "origem": ["..."] },
    "experiencias": [
      {
        "titulo": "...",
        "periodo": "...",
        "descricao": "...",
        "competencias": ["..."],
        "origem": ["..."]
      }
    ],
    "habilidades": [ { "nome": "...", "origem": ["..."] } ],
    "formacao": [
      { "curso": "...", "instituicao": "...", "situacao": "...", "origem": ["..."] }
    ],
    "cursosLivres": [ { "nome": "...", "origem": ["..."] } ],
    "disponibilidade": { "texto": "...", "origem": ["..."] }
  },
  "lacunas": [
    { "titulo": "...", "porQueImporta": "...", "origem": ["..."] }
  ],
  "caminho": [
    {
      "ordem": 1,
      "titulo": "...",
      "comoFazer": "...",
      "custo": "gratuito",
      "prazo": "...",
      "origem": ["..."]
    }
  ]
}

Quantidades:

| Campo | Mínimo | Máximo |
|---|---|---|
| experiencias | 0 | 6 |
| habilidades | 0 | 10 |
| formacao | 1 | 3 |
| cursosLivres | 0 | 6 |
| lacunas | 2 | 4 |
| caminho | 2 | 5 |

`custo` só aceita "gratuito" ou "pago".

`origem` é lista de identificadores. Use `c0` a `c10` para o que o aluno contou
na conversa e `q1` a `q22` para o que ele respondeu no questionário. Só cite
identificador que apareça de fato no texto acima. Identificador que você não
viu, ou que o aluno pulou, invalida o item inteiro.

`nome`, `cidade` e `versaoPrompt` não levam origem. Todo o resto leva."""


def _bloco_contexto(contexto: dict) -> str:
    linhas = [f"nome: {contexto.get('nome') or ''}"]
    if contexto.get("cidade"):
        linhas.append(f"q3 (cidade): {contexto['cidade']}")
    linhas.append(f"areaPrincipal: {contexto.get('areaPrincipal') or ''}")
    linhas.append(f"priorizarGratuito: {'sim' if contexto.get('priorizarGratuito') else 'não'}")
    linhas.append(f"urgenciaRenda: {contexto.get('urgenciaRenda') or URGENCIA_PADRAO}")
    for qid, texto in (contexto.get("questionario") or {}).items():
        pid = qid[1:]
        # Barreira 1 também na escrita: uma chave fora da lista nunca vira texto do prompt.
        if pid not in IDS_QUESTIONARIO_PERMITIDOS:
            continue
        linhas.append(f"{qid} ({_CURTO_QUESTIONARIO.get(pid, 'questionário')}): {texto}")
    return "\n".join(linhas)


def _bloco_conversa(respostas: dict) -> str:
    linhas = []
    for cid in IDS_CONVERSA:
        texto = respostas.get(cid)
        if texto:
            linhas.append(f"{cid} ({_CURTO_CONVERSA[cid]}): {texto}")
    return "\n".join(linhas)


def montar_prompt_curriculo(contexto: dict, respostas: dict) -> str:
    """Instruções, contexto, conversa e formato, nesta ordem. Nada mais entra."""
    return (
        f"{BLOCO_INSTRUCOES}\n\n"
        f"## Contexto do aluno\n\n{_bloco_contexto(contexto)}\n\n"
        f"## O que o aluno contou na conversa\n\n{_bloco_conversa(respostas)}\n\n"
        f"## Formato da resposta\n\n{BLOCO_FORMATO}"
    )


# ══════════════════════════════════════════════════════════════════════════════
# Conferência do resultado (seção 10.3 e prompt-curriculo.md, seção 5)
# ══════════════════════════════════════════════════════════════════════════════
# Regras de descarte, com o nome que aparece no log:
#   origem_invalida   1. origem ausente, vazia ou não sendo lista de strings
#   id_malformado     2. id fora do formato c<0-10> ou q<1-22> (inclui m..., x..., c11)
#   fora_da_lista     3. id bem formado mas fora da lista de permitidos (q7, q21, q2...)
#   nao_respondida    4. id permitido que o aluno não respondeu (inclui pergunta pulada)
#   custo_invalido       custo do caminho fora de "gratuito"/"pago"
#   campos_invalidos     item que não é objeto ou sem o texto obrigatório
# O log registra quantos itens caíram em cada regra, nunca o texto.

def ids_respondidos(contexto: dict, respostas: dict) -> frozenset:
    ids = {cid for cid, texto in (respostas or {}).items() if cid in IDS_CONVERSA and texto}
    ids |= {qid for qid, texto in (contexto.get("questionario") or {}).items() if texto}
    if contexto.get("nome"):
        ids.add("q1")
    if contexto.get("cidade"):
        ids.add("q3")
    return frozenset(ids & ORIGENS_PERMITIDAS)


def regra_de_descarte_origem(origem, respondidos: frozenset) -> Optional[str]:
    if not isinstance(origem, list) or not origem or not all(isinstance(i, str) for i in origem):
        return "origem_invalida"
    for i in origem:
        if not _FORMATO_ORIGEM.match(i):
            return "id_malformado"
    for i in origem:
        if i not in ORIGENS_PERMITIDAS:
            return "fora_da_lista"
    for i in origem:
        if i not in respondidos:
            return "nao_respondida"
    return None


def _str(item: dict, campo: str) -> str:
    return _texto_limpo(item.get(campo), MAX_CARACTERES_CAMPO)


# Campos de texto de cada tipo de item: (obrigatórios, opcionais). Só esses
# campos passam para o resultado gravado; qualquer outro é descartado.
_CAMPOS = {
    "objetivo": (("texto",), ()),
    "disponibilidade": (("texto",), ()),
    "experiencias": (("titulo", "descricao"), ("periodo",)),
    "habilidades": (("nome",), ()),
    "formacao": (("curso",), ("instituicao", "situacao")),
    "cursosLivres": (("nome",), ()),
    "lacunas": (("titulo", "porQueImporta"), ()),
    "caminho": (("titulo", "comoFazer"), ("prazo",)),
}


def _conferir_item(tipo: str, item, respondidos: frozenset, descartes: Counter) -> Optional[dict]:
    if not isinstance(item, dict):
        descartes["campos_invalidos"] += 1
        return None
    regra = regra_de_descarte_origem(item.get("origem"), respondidos)
    if regra:
        descartes[regra] += 1
        return None
    obrigatorios, opcionais = _CAMPOS[tipo]
    limpo = {}
    for campo in obrigatorios:
        valor = _str(item, campo)
        if not valor:
            descartes["campos_invalidos"] += 1
            return None
        limpo[campo] = valor
    for campo in opcionais:
        limpo[campo] = _str(item, campo)
    if tipo == "experiencias":
        comp = item.get("competencias")
        limpo["competencias"] = [
            _texto_limpo(c, 80) for c in (comp if isinstance(comp, list) else [])
            if isinstance(c, str) and c.strip()
        ][:MAX_COMPETENCIAS]
    if tipo == "caminho":
        custo = item.get("custo")
        if custo not in CUSTOS_ACEITOS:
            descartes["custo_invalido"] += 1
            return None
        limpo["custo"] = custo
    limpo["origem"] = list(dict.fromkeys(item["origem"]))
    return limpo


def _conferir_lista(tipo: str, itens, respondidos: frozenset, descartes: Counter, avisos: list) -> list:
    if not isinstance(itens, list):
        itens = []
    conferidos = [c for c in (_conferir_item(tipo, i, respondidos, descartes) for i in itens) if c]
    minimo, maximo = LIMITES[tipo]
    if len(conferidos) > maximo:
        avisos.append(f"{tipo}: {len(conferidos)} itens, cortado para {maximo}")
        conferidos = conferidos[:maximo]
    if len(conferidos) < minimo:
        avisos.append(f"{tipo}: {len(conferidos)} item(ns), abaixo do mínimo de {minimo}")
    return conferidos


def conferir_resultado(bruto, contexto: dict, respostas: dict, job_id: str = "-") -> tuple:
    """Confere o JSON do modelo e devolve (resultado, descartes, avisos).

    Levanta ValueError se a resposta não tiver a forma mínima (objeto com
    `curriculo`). Nome e cidade são sobrescritos pelos do contexto, porque o
    modelo não precisa acertar o que o sistema já sabe.
    """
    if not isinstance(bruto, dict) or not isinstance(bruto.get("curriculo"), dict):
        raise ValueError("A IA retornou uma resposta em formato inválido: falta o objeto curriculo.")
    respondidos = ids_respondidos(contexto, respostas)
    descartes: Counter = Counter()
    avisos: list = []
    cv = bruto["curriculo"]

    curriculo = {
        "nome": contexto.get("nome") or "",
        "cidade": contexto.get("cidade") or "",
        "objetivo": _conferir_item("objetivo", cv.get("objetivo"), respondidos, descartes)
        if cv.get("objetivo") is not None else None,
    }
    for tipo in ("experiencias", "habilidades", "formacao", "cursosLivres"):
        curriculo[tipo] = _conferir_lista(tipo, cv.get(tipo), respondidos, descartes, avisos)
    curriculo["disponibilidade"] = (
        _conferir_item("disponibilidade", cv.get("disponibilidade"), respondidos, descartes)
        if cv.get("disponibilidade") is not None else None
    )
    lacunas = _conferir_lista("lacunas", bruto.get("lacunas"), respondidos, descartes, avisos)
    caminho = _conferir_lista("caminho", bruto.get("caminho"), respondidos, descartes, avisos)
    for n, passo in enumerate(caminho, 1):
        passo["ordem"] = n

    total = sum(descartes.values())
    if total:
        detalhe = ", ".join(f"{regra}={n}" for regra, n in sorted(descartes.items()))
        logger.warning(f"Currículo job={job_id}: {total} item(ns) descartado(s) na conferência ({detalhe})")
    else:
        logger.info(f"Currículo job={job_id}: conferência sem descarte")
    for aviso in avisos:
        logger.warning(f"Currículo job={job_id}: {aviso}")

    resultado = {
        "versaoPrompt": VERSAO_PROMPT_CURRICULO,
        "curriculo": curriculo,
        "lacunas": lacunas,
        "caminho": caminho,
    }
    return resultado, dict(descartes), avisos
