"""Verificações sem banco do currículo: conferência do `origem`, c0, marcas e prompt.

Não usa banco nem rede. Roda em menos de um segundo, da raiz do repositório:

    .venv/Scripts/python.exe backend/testes/teste_curriculo_conferencia.py

Cobre o teste 2 da seção 10.8 do escopo: um resultado falso citando q7, q21,
um id de módulo e um id inventado tem os quatro itens descartados, e o log
registra a regra de cada descarte sem o texto. Cobre também: as quatro
regras da seção 10.3, a pergunta pulada, o custo fora do par aceito, os
limites de cardinalidade, nome e cidade sobrescritos, a validação do c0, as
marcas priorizarGratuito e urgenciaRenda, a ordem e o conteúdo do prompt, e
os exemplos da conversa sem igreja nem grupo de jovens.

O teste 1 da seção 10.8 (respostas gravadas no banco que não podem chegar ao
contexto) está em teste_curriculo_db.py, porque precisa do banco.
"""
import logging, os, sys

BACKEND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, BACKEND)
sys.stdout.reconfigure(encoding="utf-8")

import curriculo as cv

falhas = 0
def checa(cond, desc):
    global falhas
    print(("  OK    " if cond else "  FALHA ") + desc)
    if not cond:
        falhas += 1


class Captura(logging.Handler):
    def __init__(self):
        super().__init__()
        self.mensagens = []
    def emit(self, record):
        self.mensagens.append(record.getMessage())

captura = Captura()
logging.getLogger("curriculo").addHandler(captura)
logging.getLogger("curriculo").setLevel(logging.INFO)

CONTEXTO = {
    "nome": "Lucas", "cidade": "Ferraz de Vasconcelos - SP", "areaPrincipal": "Tecnologia",
    "priorizarGratuito": True, "urgenciaRenda": "alta",
    "questionario": {"q4": "Estou cursando o ensino médio", "q14": "Informática"},
}
RESPOSTAS = {"c0": "sim", "c3": "conserto celular dos amigos", "c10": "tardes"}

def item_valido(origem):
    return {"titulo": "Lacuna", "porQueImporta": "Importa.", "origem": origem}

def resultado_base(**extra):
    base = {
        "versaoPrompt": "curriculo-v1",
        "curriculo": {
            "nome": "Nome Inventado", "cidade": "Cidade Inventada",
            "objetivo": {"texto": "Primeira oportunidade.", "origem": ["c0", "q14"]},
            "experiencias": [], "habilidades": [{"nome": "Manutenção básica de celular", "origem": ["c3"]}],
            "formacao": [{"curso": "Ensino Médio", "instituicao": "Escola pública", "situacao": "Cursando", "origem": ["q4"]}],
            "cursosLivres": [], "disponibilidade": {"texto": "Tardes", "origem": ["c10"]},
        },
        "lacunas": [item_valido(["c0"]), item_valido(["q14"])],
        "caminho": [
            {"ordem": 7, "titulo": "Curso", "comoFazer": "Online.", "custo": "gratuito", "prazo": "2 meses", "origem": ["c10"]},
            {"ordem": 9, "titulo": "Portfólio", "comoFazer": "Fotos.", "custo": "gratuito", "prazo": "1 mês", "origem": ["c3"]},
        ],
    }
    base.update(extra)
    return base


print("\n== Seção 10.8, teste 2: q7, q21, módulo e id inventado são descartados ==")
TEXTOS_SECRETOS = ["RENDA-SECRETA-123", "MEDO-SECRETO-456", "SAUDE-SECRETA-789", "INVENTADO-SECRETO-000"]
falso = resultado_base(lacunas=[
    item_valido(["c0"]), item_valido(["q14"]),
    {"titulo": TEXTOS_SECRETOS[0], "porQueImporta": TEXTOS_SECRETOS[0], "origem": ["q7"]},
    {"titulo": TEXTOS_SECRETOS[1], "porQueImporta": TEXTOS_SECRETOS[1], "origem": ["c0", "q21"]},
    {"titulo": TEXTOS_SECRETOS[2], "porQueImporta": TEXTOS_SECRETOS[2], "origem": ["m04p03"]},
    {"titulo": TEXTOS_SECRETOS[3], "porQueImporta": TEXTOS_SECRETOS[3], "origem": ["x99"]},
])
captura.mensagens.clear()
res, descartes, _ = cv.conferir_resultado(falso, CONTEXTO, RESPOSTAS, "job-teste")
titulos = [l["titulo"] for l in res["lacunas"]]
checa(not any(t in titulos for t in TEXTOS_SECRETOS), f"os quatro itens saíram; sobraram {len(titulos)} lacunas válidas")
checa(descartes == {"fora_da_lista": 2, "id_malformado": 2}, f"regras registradas: {descartes}")
log = " | ".join(captura.mensagens)
checa("fora_da_lista=2" in log and "id_malformado=2" in log, "o log registra a regra de cada descarte")
checa(not any(t in log for t in TEXTOS_SECRETOS), "o log não contém o texto descartado")

print("\n== Regras da seção 10.3, uma a uma ==")
respondidos = cv.ids_respondidos(CONTEXTO, RESPOSTAS)
casos = [
    (None, "origem_invalida", "origem ausente"),
    ([], "origem_invalida", "origem vazia"),
    ("c0", "origem_invalida", "origem que não é lista"),
    (["c0", 3], "origem_invalida", "lista com algo que não é texto"),
    (["c11"], "id_malformado", "c11 não existe"),
    (["q23"], "id_malformado", "q23 não existe"),
    (["q0"], "id_malformado", "q0 não existe"),
    (["m01p01"], "id_malformado", "id de módulo"),
    (["q7"], "fora_da_lista", "renda"),
    (["q8"], "fora_da_lista", "necessidade de trabalhar"),
    (["q9"], "fora_da_lista", "capacidade de pagar (decisão 1)"),
    (["q21"], "fora_da_lista", "medo"),
    (["q2"], "fora_da_lista", "idade"),
    (["c5"], "nao_respondida", "pergunta da conversa pulada"),
    (["q11"], "nao_respondida", "pergunta do questionário sem resposta no contexto"),
    (["c0", "c3", "q4"], None, "ids respondidos e permitidos"),
    (["q1"], None, "q1, porque o nome está no contexto"),
    (["q3"], None, "q3, porque a cidade está no contexto"),
]
for origem, esperado, desc in casos:
    obtido = cv.regra_de_descarte_origem(origem, respondidos)
    checa(obtido == esperado, f"{desc}: {obtido}")

print("\n== A lista é positiva: um id novo fica de fora sem ninguém precisar proibi-lo ==")
checa("q22" not in cv.ORIGENS_PERMITIDAS and "q13" not in cv.ORIGENS_PERMITIDAS,
      "q13 e q22 não estão na lista e portanto são recusadas")
checa(not ({"q7", "q8", "q9", "q21"} & cv.ORIGENS_PERMITIDAS), "q7, q8, q9 e q21 fora da lista")
checa(not any(i.startswith("m") for i in cv.ORIGENS_PERMITIDAS), "nenhum id de módulo na lista")

print("\n== Nome, cidade, custo, ordem e cardinalidade ==")
res, descartes, avisos = cv.conferir_resultado(resultado_base(), CONTEXTO, RESPOSTAS)
checa(res["curriculo"]["nome"] == "Lucas" and res["curriculo"]["cidade"] == CONTEXTO["cidade"],
      "nome e cidade sobrescritos pelos do contexto")
checa([p["ordem"] for p in res["caminho"]] == [1, 2], "ordem do caminho renumerada a partir de 1")
checa(descartes == {} and avisos == [], f"resultado limpo passa inteiro: {descartes}, {avisos}")
checa(res["versaoPrompt"] == "curriculo-v1", "versaoPrompt fixada pelo backend")

custo = resultado_base(caminho=[
    {"titulo": "A", "comoFazer": "x", "custo": "barato", "prazo": "1 mês", "origem": ["c0"]},
    {"titulo": "B", "comoFazer": "x", "custo": "gratuito", "prazo": "1 mês", "origem": ["c0"]},
])
res, descartes, avisos = cv.conferir_resultado(custo, CONTEXTO, RESPOSTAS)
checa(descartes.get("custo_invalido") == 1 and len(res["caminho"]) == 1, "custo fora do par aceito invalida o passo")
checa(any("caminho" in a and "abaixo do mínimo" in a for a in avisos), "caminho abaixo do mínimo gera aviso")

muitas = resultado_base()
muitas["curriculo"]["habilidades"] = [{"nome": f"H{i}", "origem": ["c3"]} for i in range(14)]
res, _, avisos = cv.conferir_resultado(muitas, CONTEXTO, RESPOSTAS)
checa(len(res["curriculo"]["habilidades"]) == 10 and any("cortado para 10" in a for a in avisos),
      "habilidades acima do máximo são cortadas em 10")

extra = resultado_base()
extra["curriculo"]["habilidades"] = [{"nome": "H", "origem": ["c3"], "observacao": "campo inventado"}]
res, _, _ = cv.conferir_resultado(extra, CONTEXTO, RESPOSTAS)
checa("observacao" not in res["curriculo"]["habilidades"][0], "campo fora do schema não é gravado")

curto = {"curriculo": {"objetivo": {"texto": "x", "origem": ["c5"]}}}
res, descartes, avisos = cv.conferir_resultado(curto, CONTEXTO, RESPOSTAS)
checa(res["curriculo"]["objetivo"] is None and descartes == {"nao_respondida": 1},
      "objetivo citando pergunta pulada sai, e o currículo fica curto em vez de inventado")
for invalido in (None, [], "texto", {"lacunas": []}):
    try:
        cv.conferir_resultado(invalido, CONTEXTO, RESPOSTAS)
        checa(False, f"resposta sem objeto curriculo deveria falhar: {invalido!r}")
    except ValueError:
        checa(True, f"resposta sem objeto curriculo é recusada: {invalido!r}")

print("\n== c0: 'sim' ou área secundária do plano, e nada mais (decisão 5) ==")
areas = ["Design Gráfico", "Administração"]
r, area = cv.validar_respostas_conversa({"c0": "Sim", "c1": "  cuido  do\nirmão  ", "c2": "", "c3": None}, areas)
checa(area is None and r == {"c0": "sim", "c1": "cuido do irmão"},
      f"sim confirma a área; vazio e nulo contam como pulada; espaços e quebras juntados: {r}")
r, area = cv.validar_respostas_conversa({"c0": "design gráfico"}, areas)
checa(area == "Design Gráfico" and r["c0"] == "Design Gráfico", "área secundária escolhida volta com o nome exato")
for ruim, desc in [({"c0": "Medicina"}, "área que não está no plano"), ({}, "c0 ausente"),
                   ({"c0": ""}, "c0 vazio"), ({"c0": "sim", "c11": "x"}, "pergunta desconhecida"),
                   ({"c0": "sim", "c1": 5}, "resposta que não é texto"), (["c0"], "corpo que não é objeto")]:
    try:
        cv.validar_respostas_conversa(ruim, areas)
        checa(False, f"deveria recusar: {desc}")
    except ValueError:
        checa(True, f"recusa: {desc}")
r, _ = cv.validar_respostas_conversa({"c0": "sim", "c1": "a" * 5000}, areas)
checa(len(r["c1"]) == cv.MAX_CARACTERES_RESPOSTA, "resposta longa cortada no limite")

print("\n== Marcas (decisão 1) ==")
def marcas(q7, q8, q9):
    rt = {pid: {"valor": v} for pid, v in (("7", q7), ("8", q8), ("9", q9)) if v is not None}
    return cv.calcular_marcas(rt)
checa(marcas("D", "D", "D")["priorizarGratuito"] is False, "as três na folga: desliga")
checa(marcas("D", "D", "C")["priorizarGratuito"] is False, "q9 C também é folga")
checa(marcas("A", "D", "D")["priorizarGratuito"] is True, "só a renda aperta: liga")
checa(marcas("D", "A", "D")["priorizarGratuito"] is True, "só a necessidade de trabalhar aperta: liga")
checa(marcas("D", "D", "A")["priorizarGratuito"] is True, "só a capacidade de pagar aperta: liga")
checa(marcas("E", "D", "D")["priorizarGratuito"] is True, "renda 'prefiro não informar' liga")
checa(marcas(None, "D", "D")["priorizarGratuito"] is True, "resposta ausente liga")
checa(marcas("Z", "D", "D")["priorizarGratuito"] is True, "letra desconhecida liga")
checa([marcas("D", x, "D")["urgenciaRenda"] for x in ("A", "B", "C", "D", None)] == ["alta", "media", "media", "baixa", "media"],
      "urgenciaRenda pela q8")

print("\n== Prompt: ordem, conteúdo e o que nunca entra ==")
ctx = dict(CONTEXTO, questionario={**CONTEXTO["questionario"], "q7": "RENDA-NO-CONTEXTO", "q21": "MEDO-NO-CONTEXTO"})
p = cv.montar_prompt_curriculo(ctx, {"c0": "sim", "c3": "conserto celular", "c5": ""})
posicoes = [p.find(t) for t in ("Você está escrevendo o PRIMEIRO currículo", "## Contexto do aluno",
                                 "## O que o aluno contou na conversa", "## Formato da resposta")]
checa(all(x >= 0 for x in posicoes) and posicoes == sorted(posicoes), "instruções, contexto, conversa e formato, nesta ordem")
checa("RENDA-NO-CONTEXTO" not in p and "MEDO-NO-CONTEXTO" not in p,
      "chave fora da lista no contexto não vira texto do prompt (barreira 1 na escrita)")
checa("c3 (para que as pessoas procuram o aluno): conserto celular" in p, "pergunta da conversa com o enunciado curto antes do texto")
checa("c5 (" not in p, "pergunta pulada não aparece")
checa("priorizarGratuito: sim" in p and "urgenciaRenda: alta" in p, "marcas no contexto")
checa("q4 (situação escolar): Estou cursando o ensino médio" in p, "questionário com id e enunciado")
checa(cv.BLOCO_INSTRUCOES.startswith("Você está escrevendo o PRIMEIRO currículo profissional")
      and cv.BLOCO_INSTRUCOES.endswith("Prazos em meses contados de hoje, nunca datas fixas."),
      "bloco de instruções completo, do começo ao fim do prompt-curriculo.md")

print("\n== Exemplos da conversa sem igreja nem grupo de jovens (decisão 8) ==")
texto_conversa = " ".join(
    (q["texto"] + " " + " ".join(q["exemplos"])).lower() for q in cv.PERGUNTAS_CONVERSA)
checa("igreja" not in texto_conversa and "jovens" not in texto_conversa, "nenhuma menção")
checa("grupo da comunidade" in texto_conversa and "projeto do bairro" in texto_conversa and "time" in texto_conversa,
      "usa grupo da comunidade, projeto do bairro e time")
checa([q["id"] for q in cv.PERGUNTAS_CONVERSA] == [f"c{i}" for i in range(11)], "c0 a c10, nesta ordem")

print(f"\n{'TUDO OK' if falhas == 0 else f'{falhas} FALHA(S)'}")
sys.exit(1 if falhas else 0)
