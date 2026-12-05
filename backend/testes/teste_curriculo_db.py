"""Verificações do currículo contra o banco: migração, flags, barreiras, limpeza e recuperação.

Contra qual banco: SOMENTE o MySQL local do docker-compose (127.0.0.1:3306).
O host é fixo e o .env não é usado para o banco: o script cria e APAGA os
bancos teste_cv e teste_cv_mig. O banco de desenvolvimento programando_futuro
não é tocado.

A IA é a simulada (IA_SIMULADA=true, espera de décimos de segundo). Nenhuma
chamada real sai da máquina, e ANTHROPIC_API_KEY recebe um valor falso antes
de importar main.py.

Como rodar, da raiz do repositório, com o container do banco no ar
(docker compose up -d):

    TESTE_MYSQL_ROOT_PASSWORD=<MYSQL_ROOT_PASSWORD do docker-compose.yml> \\
        .venv/Scripts/python.exe backend/testes/teste_curriculo_db.py

Leva poucos segundos.

Cobre:
- migração: banco antigo com job existente recebe tipo='plano'; a tabela
  nasce com o charset e a collation reais de usuarios.id e jobs.id, mesmo
  diferentes entre si; segunda execução não muda nada; coluna tipo existente
  e errada faz a migração falhar sem alterá-la;
- flags: migração falhando com a coluna vinda de antes deixa JOBS_TEM_TIPO
  ligada e CURRICULO_DISPONIVEL desligada; rotas respondem 503; job de
  currículo órfão nesse estado é encerrado como erro, nunca gerado como plano;
- seção 10.8, teste 1: respostas gravadas em q7, q8, q9, q21 e nos módulos
  não aparecem no contexto montado nem no prompt, e as marcas aparecem;
- c0: área secundária troca o areaPrincipal no backend; c0 inválido dá 400;
  sem plano dá 409; geração em andamento dá 409;
- fluxo completo com a IA simulada: conclui, grava o resultado conferido e
  troca o texto da conversa pelos ids; status só para o dono; gerar de novo
  zera o resultado anterior;
- limpeza: estados terminais, job parado além do limite, job sem job_id;
  conta do atualizado_em e não do criado_em; preserva curriculos.atualizado_em;
- job recuperado que encontra só os ids termina em erro pedindo para refazer
  a conversa, e a IA não é chamada;
- recuperação por tipo, tipo desconhecido, e o admin contando só plano.
"""
import asyncio, json, logging, os, sys, warnings

BACKEND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, BACKEND)

ROOT_PASSWORD = os.environ.get("TESTE_MYSQL_ROOT_PASSWORD")
if not ROOT_PASSWORD:
    sys.exit("Defina TESTE_MYSQL_ROOT_PASSWORD com a senha de root do MySQL local (docker-compose.yml).")

os.environ["ANTHROPIC_API_KEY"] = "chave-falsa-de-teste-0000"
os.environ["AMBIENTE"] = "local"
os.environ["JWT_SECRET"] = "segredo-falso-de-teste"
os.environ["ADMIN_SECRET"] = "admin-falso-de-teste"
os.environ["IA_SIMULADA"] = "true"
os.environ["IA_SIMULADA_ESPERA_CURRICULO"] = "0.05,0.1"
os.environ["IA_SIMULADA_FALHA"] = "0"
os.environ.pop("IA_MAX_RECUPERACOES", None)

sys.stdout.reconfigure(encoding="utf-8")
warnings.filterwarnings("ignore", category=Warning, module="aiomysql")

import aiomysql
from fastapi import HTTPException
import main
import curriculo as cv
from migracoes.curriculo import (
    migrar_curriculo, verificar_jobs_tipo, verificar_tabela_curriculos, MigracaoCurriculoFalhou,
)

logging.getLogger().setLevel(logging.CRITICAL)

BANCO = "teste_cv"
BANCO_MIG = "teste_cv_mig"
falhas = 0

def checa(cond, desc):
    global falhas
    print(("  OK    " if cond else "  FALHA ") + desc, flush=True)
    if not cond:
        falhas += 1


async def conectar(db=None):
    return await aiomysql.connect(host="127.0.0.1", port=3306, user="root",
                                  password=ROOT_PASSWORD, db=db, autocommit=True, charset="utf8mb4")

async def sql(consulta, params=(), db=BANCO, um=False):
    c = await conectar(db)
    try:
        async with c.cursor() as cur:
            await cur.execute(consulta, params)
            return (await cur.fetchone()) if um else (await cur.fetchall())
    finally:
        c.close()

async def esperar_tarefas():
    for _ in range(50):
        pendentes = [t for t in list(main._tarefas_curriculo) + list(main._tarefas_recuperacao) if not t.done()]
        if not pendentes:
            return
        await asyncio.gather(*pendentes, return_exceptions=True)
    await asyncio.sleep(0.05)

async def codigo_http(coro):
    """Executa a rota e devolve (status, codigo) se ela levantar HTTPException, ou (200, resposta)."""
    try:
        return 200, await coro
    except HTTPException as e:
        detalhe = e.detail if isinstance(e.detail, dict) else {}
        return e.status_code, detalhe.get("codigo")

PLANO = {"areaPrincipal": "Tecnologia da Informação",
         "areasSecundarias": [{"nome": "Design Gráfico", "percentual": 70}, {"nome": "Administração"}]}

async def criar_aluno(uid, com_plano=True, respostas_teste=None):
    await sql("INSERT INTO usuarios (id, nome, email, senha, aceite_lgpd) VALUES (%s, %s, %s, 'x', TRUE)",
              (uid, "Lucas Teste", f"{uid}@teste.local"))
    if com_plano:
        await sql("INSERT INTO perfis (usuario_id, dados) VALUES (%s, %s)", (uid, json.dumps(PLANO)))
    for pid, valor, livre in (respostas_teste or []):
        await sql("INSERT INTO respostas_teste (usuario_id, pergunta_id, valor, texto_livre) VALUES (%s,%s,%s,%s)",
                  (uid, pid, valor, livre))
    return {"id": uid, "nome": "Lucas Teste", "cidade": None}

async def linha_curriculo(uid):
    r = await sql("SELECT respostas, contexto, resultado, job_id, atualizado_em FROM curriculos WHERE usuario_id=%s",
                  (uid,), um=True)
    if not r:
        return None
    carrega = lambda v: json.loads(v) if isinstance(v, str) else v
    return {"respostas": carrega(r[0]), "contexto": carrega(r[1]), "resultado": carrega(r[2]),
            "job_id": r[3], "atualizado_em": r[4]}

async def zerar():
    """Cada cenário começa sem alunos: apagar o aluno apaga jobs, perfis e currículos (CASCADE)."""
    await esperar_tarefas()
    await sql("DELETE FROM usuarios")

async def job(job_id):
    return await sql("SELECT status, erro, tipo FROM jobs WHERE id=%s", (job_id,), um=True)


# ══════════════════════════════════════════════════════════════════════════════
async def cenario_migracao():
    print("\n== Migração: banco antigo, collations reais, idempotência ==")
    c = await conectar()
    async with c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {BANCO_MIG}")
        await cur.execute(f"CREATE DATABASE {BANCO_MIG} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    c.close()
    # usuarios e jobs com collations diferentes entre si e diferentes do
    # padrão do banco: a FK só é aceita se a tabela nova copiar cada uma.
    await sql("CREATE TABLE usuarios (id VARCHAR(36) CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci PRIMARY KEY)",
              db=BANCO_MIG)
    await sql("""CREATE TABLE jobs (
        id VARCHAR(36) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci PRIMARY KEY,
        usuario_id VARCHAR(36) NOT NULL, status VARCHAR(20), atualizado_em DATETIME)""", db=BANCO_MIG)
    await sql("INSERT INTO usuarios VALUES ('u1')", db=BANCO_MIG)
    await sql("INSERT INTO jobs (id, usuario_id, status) VALUES ('j-antigo', 'u1', 'concluido')", db=BANCO_MIG)

    conn = await conectar(BANCO_MIG)
    try:
        await migrar_curriculo(conn)
        (tipo,) = await sql("SELECT tipo FROM jobs WHERE id='j-antigo'", db=BANCO_MIG, um=True)
        checa(tipo == "plano", "job que já existia recebeu tipo='plano'")
        checa(await verificar_jobs_tipo(conn), "verificar_jobs_tipo: coluna correta")
        checa(await verificar_tabela_curriculos(conn) == [], "verificar_tabela_curriculos: sem problemas")
        cols = await sql("SELECT COLUMN_NAME, COLLATION_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s "
                         "AND TABLE_NAME='curriculos' AND COLUMN_NAME IN ('usuario_id','job_id')", (BANCO_MIG,), db=BANCO_MIG)
        cols = dict(cols)
        checa(cols == {"usuario_id": "utf8mb4_general_ci", "job_id": "utf8mb4_unicode_ci"},
              f"collations copiadas das colunas referenciadas: {cols}")
        await sql("INSERT INTO curriculos (usuario_id, job_id, respostas, contexto, versao_prompt) "
                  "VALUES ('u1', 'j-antigo', '{}', '{}', 'curriculo-v1')", db=BANCO_MIG)
        checa(True, "FK aceita linha que bate com usuarios e jobs")
        try:
            await sql("INSERT INTO curriculos (usuario_id, respostas, contexto, versao_prompt) "
                      "VALUES ('nao-existe', '{}', '{}', 'v')", db=BANCO_MIG)
            checa(False, "FK deveria recusar usuario_id inexistente")
        except Exception:
            checa(True, "FK recusa usuario_id que não existe em usuarios")

        await migrar_curriculo(conn)
        (n,) = await sql("SELECT COUNT(*) FROM curriculos", db=BANCO_MIG, um=True)
        checa(n == 1, "segunda execução não muda nada (idempotente)")

        await sql("DELETE FROM jobs WHERE id='j-antigo'", db=BANCO_MIG)
        (job_id,) = await sql("SELECT job_id FROM curriculos", db=BANCO_MIG, um=True)
        checa(job_id is None, "apagar o job deixa curriculos.job_id NULL (ON DELETE SET NULL)")
        await sql("DELETE FROM usuarios WHERE id='u1'", db=BANCO_MIG)
        (n,) = await sql("SELECT COUNT(*) FROM curriculos", db=BANCO_MIG, um=True)
        checa(n == 0, "apagar o aluno apaga o currículo (ON DELETE CASCADE)")

        print("\n== Migração: coluna tipo existente e errada não é alterada ==")
        await sql("DROP TABLE curriculos", db=BANCO_MIG)
        await sql("ALTER TABLE jobs DROP COLUMN tipo", db=BANCO_MIG)
        await sql("ALTER TABLE jobs ADD COLUMN tipo VARCHAR(10) NULL", db=BANCO_MIG)
        try:
            await migrar_curriculo(conn)
            checa(False, "deveria falhar com a coluna errada")
        except MigracaoCurriculoFalhou:
            checa(True, "migração falha com tipo VARCHAR(10) NULL")
        (tipo_col,) = await sql("SELECT COLUMN_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s "
                                "AND TABLE_NAME='jobs' AND COLUMN_NAME='tipo'", (BANCO_MIG,), db=BANCO_MIG, um=True)
        checa(tipo_col == "varchar(10)", "coluna errada ficou como estava")
        checa(not await verificar_jobs_tipo(conn), "verificar_jobs_tipo: incorreta")
        checa("a tabela curriculos não existe" in await verificar_tabela_curriculos(conn),
              "verificar_tabela_curriculos aponta a tabela ausente")
    finally:
        conn.close()
        await sql(f"DROP DATABASE IF EXISTS {BANCO_MIG}", db=None)


# ══════════════════════════════════════════════════════════════════════════════
async def cenario_flags():
    print("\n== Flags: subida normal liga as duas ==")
    await main.preparar_curriculo()
    checa(main.JOBS_TEM_TIPO and main.CURRICULO_DISPONIVEL, "JOBS_TEM_TIPO e CURRICULO_DISPONIVEL ligadas")

    print("\n== Flags: migração falha, coluna veio de antes (decisão 2) ==")
    original = main.migrar_curriculo
    async def falha(conn):
        raise RuntimeError("falha simulada da migração")
    main.migrar_curriculo = falha
    try:
        await main.preparar_curriculo()
        checa(main.JOBS_TEM_TIPO is True, "JOBS_TEM_TIPO continua ligada: a coluna existe e está correta")
        checa(main.CURRICULO_DISPONIVEL is False, "CURRICULO_DISPONIVEL desligada: a migração não passou nesta subida")
        aluno = await criar_aluno("u-flag")
        for nome, coro in [
            ("conversa", main.curriculo_conversa(usuario=aluno)),
            ("gerar", main.curriculo_gerar(main.GerarCurriculoBody(respostas={"c0": "sim"}), usuario=aluno)),
            ("status", main.curriculo_status(jobId="x", usuario=aluno)),
            ("obter", main.curriculo_obter(usuario=aluno)),
        ]:
            st, codigo = await codigo_http(coro)
            checa((st, codigo) == (503, "CURRICULO_INDISPONIVEL"), f"rota {nome} responde 503 ({st}, {codigo})")

        # Job de currículo órfão de uma subida anterior: com o currículo
        # desligado, ele é encerrado. Nunca vira geração de plano.
        disparos = []
        async def gravar_plano(job_id, uid, usuario, origem="Job"):
            disparos.append(("plano", job_id))
        async def gravar_cv(job_id, uid, usuario=None, origem="Currículo"):
            disparos.append(("curriculo", job_id))
        plano_orig, cv_orig = main.processar_resultado_ia_db, main.processar_curriculo_db
        main.processar_resultado_ia_db, main.processar_curriculo_db = gravar_plano, gravar_cv
        try:
            await sql("INSERT INTO jobs (id, usuario_id, status, tipo, tentativas, criado_em, atualizado_em) "
                      "VALUES ('j-orfao-cv', 'u-flag', 'processando', 'curriculo', 1, NOW() - INTERVAL 1 HOUR, NOW() - INTERVAL 1 HOUR)")
            await main.recuperar_jobs_orfaos()
            await esperar_tarefas()
            st, erro, _ = await job("j-orfao-cv")
            checa(disparos == [], f"nada foi disparado, nem como plano: {disparos}")
            checa(st == "erro" and "Currículo desligado" in (erro or ""), f"job encerrado como erro: {st}")
        finally:
            main.processar_resultado_ia_db, main.processar_curriculo_db = plano_orig, cv_orig
    finally:
        main.migrar_curriculo = original
        await main.preparar_curriculo()
    checa(main.CURRICULO_DISPONIVEL, "subida seguinte, com a migração ok, liga de novo")


# ══════════════════════════════════════════════════════════════════════════════
async def cenario_barreiras():
    await zerar()
    print("\n== Seção 10.8, teste 1: o que é proibido não chega ao contexto ==")
    marcadores = {
        "q7": "RENDA-MARCADOR-7", "q8": "TRABALHO-MARCADOR-8", "q9": "PAGAR-MARCADOR-9",
        "q21": "MEDO-MARCADOR-21", "q2": "IDADE-MARCADOR-2",
        "m04p03": "SAUDE-MARCADOR-M4P3", "m04p04": "RELIGIAO-MARCADOR-M4P4", "m01p01": "MODULO-MARCADOR-M1",
    }
    aluno = await criar_aluno("u-barreira", respostas_teste=[
        ("1", "Lucas", ""), ("2", marcadores["q2"], marcadores["q2"]), ("3", "Ferraz de Vasconcelos - SP", ""),
        ("4", "A", ""), ("7", "A", marcadores["q7"]), ("8", "A", marcadores["q8"]),
        ("9", "A", marcadores["q9"]), ("14", "C", "informática e redes"),
        ("19", "B", "ajudo no mercado do meu tio"), ("21", "C", marcadores["q21"]),
    ])
    for mid, pid in (("04", "m04p03"), ("04", "m04p04"), ("01", "m01p01")):
        await sql("INSERT INTO respostas_modulo (usuario_id, modulo_id, pergunta_id, valor, texto_livre) "
                  "VALUES (%s, %s, %s, 'B', %s)", ("u-barreira", mid, pid, marcadores[pid]))

    disparos = []
    async def nao_gera(job_id, uid, usuario=None, origem="Currículo"):
        disparos.append(job_id)
    cv_orig = main.processar_curriculo_db
    main.processar_curriculo_db = nao_gera
    try:
        st, resp = await codigo_http(main.curriculo_gerar(
            main.GerarCurriculoBody(respostas={"c0": "sim", "c1": "cuido do meu irmão"}), usuario=aluno))
        await esperar_tarefas()
        checa(st == 200 and resp.get("jobId"), f"geração aceita ({st})")
        linha = await linha_curriculo("u-barreira")
        bruto = json.dumps(linha["contexto"], ensure_ascii=False)
        vazou = [k for k, m in marcadores.items() if m in bruto]
        checa(vazou == [], f"nenhuma resposta proibida no contexto gravado (vazou: {vazou})")
        prompt = cv.montar_prompt_curriculo(linha["contexto"], linha["respostas"])
        vazou = [k for k, m in marcadores.items() if m in prompt]
        checa(vazou == [], f"nenhuma resposta proibida no prompt (vazou: {vazou})")
        ctx = linha["contexto"]
        checa(ctx["priorizarGratuito"] is True and ctx["urgenciaRenda"] == "alta",
              f"marcas no lugar de q7, q8 e q9: {ctx['priorizarGratuito']}, {ctx['urgenciaRenda']}")
        checa(set(ctx["questionario"]) == {"q4", "q14", "q19"}, f"só ids da lista no questionário: {sorted(ctx['questionario'])}")
        checa("informática e redes" in bruto and "mercado do meu tio" in bruto, "texto livre permitido (q14, q19) entra")
        checa(ctx["nome"] == "Lucas" and ctx["cidade"] == "Ferraz de Vasconcelos - SP", "nome e cidade do questionário")
        checa("cuido do meu irmão" not in bruto, "texto da conversa não entra no contexto (decisão 4)")
        checa(linha["respostas"] == {"c0": "sim", "c1": "cuido do meu irmão"}, "texto da conversa fica em respostas")
        st_job = await job(resp["jobId"])
        checa(st_job[2] == "curriculo", "job criado com tipo='curriculo'")

        print("\n== c0, plano ausente e geração em andamento ==")
        st, codigo = await codigo_http(main.curriculo_gerar(
            main.GerarCurriculoBody(respostas={"c0": "sim"}), usuario=aluno))
        checa((st, codigo) == (409, "CURRICULO_EM_GERACAO"), f"segunda geração com a primeira em andamento: {st} {codigo}")
        await sql("UPDATE jobs SET status='concluido' WHERE id=%s", (resp["jobId"],))

        st, resp2 = await codigo_http(main.curriculo_gerar(
            main.GerarCurriculoBody(respostas={"c0": "design gráfico", "c3": "faço arte no Canva"}), usuario=aluno))
        linha = await linha_curriculo("u-barreira")
        checa(st == 200 and linha["contexto"]["areaPrincipal"] == "Design Gráfico",
              f"c0 com área secundária troca o areaPrincipal no backend: {linha['contexto']['areaPrincipal']}")
        checa(linha["respostas"]["c0"] == "Design Gráfico", "c0 gravado com o nome exato da área")
        await sql("UPDATE jobs SET status='concluido' WHERE id=%s", (resp2["jobId"],))

        for ruim in ({"c0": "Medicina"}, {"c1": "sem c0"}, {"c0": "sim", "c12": "x"}):
            st, codigo = await codigo_http(main.curriculo_gerar(main.GerarCurriculoBody(respostas=ruim), usuario=aluno))
            checa((st, codigo) == (400, "RESPOSTA_INVALIDA"), f"{list(ruim)}: {st} {codigo}")

        sem_plano = await criar_aluno("u-sem-plano", com_plano=False)
        for nome, coro in [("conversa", main.curriculo_conversa(usuario=sem_plano)),
                           ("gerar", main.curriculo_gerar(main.GerarCurriculoBody(respostas={"c0": "sim"}), usuario=sem_plano))]:
            st, codigo = await codigo_http(coro)
            checa((st, codigo) == (409, "PERFIL_NAO_GERADO"), f"sem plano, {nome}: {st} {codigo}")

        st, conversa = await codigo_http(main.curriculo_conversa(usuario=aluno))
        checa(st == 200 and conversa["areaPrincipal"] == PLANO["areaPrincipal"]
              and conversa["areasSecundarias"] == ["Design Gráfico", "Administração"]
              and len(conversa["perguntas"]) == 11, "conversa devolve área, áreas secundárias e 11 perguntas")
    finally:
        main.processar_curriculo_db = cv_orig


# ══════════════════════════════════════════════════════════════════════════════
async def cenario_fluxo_completo():
    await zerar()
    print("\n== Fluxo completo com a IA simulada ==")
    aluno = await criar_aluno("u-fluxo", respostas_teste=[("1", "Ana", ""), ("3", "Suzano - SP", ""), ("4", "A", "")])
    st, resp = await codigo_http(main.curriculo_gerar(
        main.GerarCurriculoBody(respostas={"c0": "sim", "c1": "ajudo em casa", "c10": "tardes"}), usuario=aluno))
    checa(st == 200, f"geração aceita ({st})")
    await esperar_tarefas()
    status = await main.curriculo_status(jobId=resp["jobId"], usuario=aluno)
    checa(status == {"status": "concluido"}, f"status: {status}")
    linha = await linha_curriculo("u-fluxo")
    res = linha["resultado"]
    checa(res and res["curriculo"]["nome"] == "Ana" and res["curriculo"]["cidade"] == "Suzano - SP",
          "nome e cidade vêm do contexto, não do modelo")
    checa(len(res["curriculo"]["experiencias"]) == 1, "experiência citando c1 respondida ficou")
    checa(linha["respostas"] == ["c0", "c1", "c10"], f"texto da conversa trocado pelos ids: {linha['respostas']}")
    obtido = await main.curriculo_obter(usuario=aluno)
    checa(obtido["status"] == "concluido" and obtido["resultado"] == res and "respostas" not in obtido,
          "GET /api/curriculo devolve o resultado e nunca a conversa")

    outro = await criar_aluno("u-outro")
    st, codigo = await codigo_http(main.curriculo_status(jobId=resp["jobId"], usuario=outro))
    checa((st, codigo) == (404, "JOB_NAO_ENCONTRADO"), "status do job de outro aluno: 404")

    print("\n== Pergunta pulada: item que a cita sai ==")
    aluno2 = await criar_aluno("u-pulou", respostas_teste=[("4", "A", "")])
    await main.curriculo_gerar(main.GerarCurriculoBody(respostas={"c0": "sim"}), usuario=aluno2)
    await esperar_tarefas()
    res2 = (await linha_curriculo("u-pulou"))["resultado"]
    checa(res2["curriculo"]["experiencias"] == [], "experiência citando c1, que foi pulada, foi descartada")
    checa(len(res2["lacunas"]) == 2 and len(res2["caminho"]) == 2, "o resto do currículo continua")

    print("\n== Gerar de novo zera o resultado anterior (decisão 7) ==")
    cv_orig = main.processar_curriculo_db
    async def nao_gera(job_id, uid, usuario=None, origem="Currículo"):
        pass
    main.processar_curriculo_db = nao_gera
    try:
        await main.curriculo_gerar(main.GerarCurriculoBody(respostas={"c0": "sim", "c2": "vendo geladinho"}), usuario=aluno)
        await esperar_tarefas()
        linha = await linha_curriculo("u-fluxo")
        checa(linha["resultado"] is None, "resultado anterior apagado")
        checa(linha["respostas"] == {"c0": "sim", "c2": "vendo geladinho"}, "respostas novas no lugar")
        obtido = await main.curriculo_obter(usuario=aluno)
        checa(obtido["status"] == "processando" and obtido["resultado"] is None, "GET mostra a geração em andamento")
    finally:
        main.processar_curriculo_db = cv_orig


# ══════════════════════════════════════════════════════════════════════════════
async def cenario_limpeza():
    await zerar()
    print("\n== Limpeza do texto da conversa (decisão 3) ==")
    limite = main.LIMITE_LIMPEZA_CONVERSA_S
    casos = {
        # nome: (status, segundos desde o atualizado_em, segundos desde o criado_em, deve limpar)
        "l-concluido": ("concluido", 5, 5, True),
        "l-erro": ("erro", 5, 5, True),
        "l-vivo": ("processando", 5, 5, False),
        "l-parado": ("processando", limite + 60, limite + 60, True),
        # Criado há 10 horas, mas recuperado há pouco: o criado_em diria
        # "vencido", o atualizado_em diz "vivo". Vale o atualizado_em.
        "l-recuperado": ("processando", 10, 36000, False),
        "l-sem-job": ("concluido", 5, 5, True),
    }
    for nome, (status, idade_hb, idade, _) in casos.items():
        await criar_aluno(nome, com_plano=False)
        await sql("INSERT INTO jobs (id, usuario_id, status, tipo, tentativas, criado_em, atualizado_em) VALUES "
                  "(%s, %s, %s, 'curriculo', 1, NOW() - INTERVAL %s SECOND, NOW() - INTERVAL %s SECOND)",
                  (f"j-{nome}", nome, status, idade, idade_hb))
        await sql("INSERT INTO curriculos (usuario_id, job_id, respostas, contexto, resultado, versao_prompt, atualizado_em) "
                  "VALUES (%s, %s, %s, '{}', NULL, 'curriculo-v1', '2026-01-01 10:00:00')",
                  (nome, f"j-{nome}", json.dumps({"c0": "sim", "c4": "TEXTO-DO-ALUNO"})))
    await sql("DELETE FROM jobs WHERE id='j-l-sem-job'")

    n = await main.limpar_respostas_curriculo()
    checa(n == 4, f"quatro linhas limpas: {n}")
    for nome, (_, _, _, deve) in casos.items():
        linha = await linha_curriculo(nome)
        limpou = linha["respostas"] == ["c0", "c4"]
        manteve = linha["respostas"] == {"c0": "sim", "c4": "TEXTO-DO-ALUNO"}
        checa(limpou if deve else manteve, f"{nome}: {'limpo' if deve else 'mantido'} ({linha['respostas']})")
        checa(str(linha["atualizado_em"]) == "2026-01-01 10:00:00", f"{nome}: atualizado_em preservado")
    checa(await main.limpar_respostas_curriculo() == 0, "segunda limpeza não encontra nada")


# ══════════════════════════════════════════════════════════════════════════════
async def cenario_recuperacao():
    await zerar()
    print("\n== Job recuperado que encontra só os ids: erro, sem gerar ==")
    chamadas = []
    ia_orig = main.chamar_ia_curriculo
    async def ia_proibida(prompt, job_id):
        chamadas.append(job_id)
        raise AssertionError("a IA não podia ser chamada")
    main.chamar_ia_curriculo = ia_proibida
    try:
        await criar_aluno("u-ids", com_plano=False)
        await sql("INSERT INTO jobs (id, usuario_id, status, tipo, tentativas, criado_em, atualizado_em) VALUES "
                  "('j-ids', 'u-ids', 'processando', 'curriculo', 1, NOW() - INTERVAL 1 HOUR, NOW() - INTERVAL 1 HOUR)")
        await sql("INSERT INTO curriculos (usuario_id, job_id, respostas, contexto, versao_prompt) "
                  "VALUES ('u-ids', 'j-ids', '[\"c0\", \"c1\"]', '{\"nome\": \"X\"}', 'curriculo-v1')")
        r = await main.recuperar_jobs_orfaos()
        await esperar_tarefas()
        st, erro, _ = await job("j-ids")
        checa(r["reenfileirado"] == 1, f"o job órfão foi reenfileirado como currículo: {r}")
        checa(chamadas == [], "a IA não foi chamada")
        checa(st == "erro" and "Refaça a conversa" in (erro or ""), f"job em erro pedindo para refazer a conversa: {st}")
        checa((await linha_curriculo("u-ids"))["resultado"] is None, "nenhum resultado gravado a partir dos ids")
    finally:
        main.chamar_ia_curriculo = ia_orig

    print("\n== Recuperação escolhe a função pelo tipo ==")
    disparos = []
    async def gravar_plano(job_id, uid, usuario, origem="Job"):
        disparos.append(("plano", job_id))
    async def gravar_cv(job_id, uid, usuario=None, origem="Currículo"):
        disparos.append(("curriculo", job_id))
    plano_orig, cv_orig = main.processar_resultado_ia_db, main.processar_curriculo_db
    main.processar_resultado_ia_db, main.processar_curriculo_db = gravar_plano, gravar_cv
    try:
        await criar_aluno("u-rec", com_plano=False)
        for jid, tipo in (("j-rec-plano", "plano"), ("j-rec-cv", "curriculo"), ("j-rec-xyz", "xyz")):
            await sql("INSERT INTO jobs (id, usuario_id, status, tipo, tentativas, criado_em, atualizado_em) VALUES "
                      "(%s, 'u-rec', 'processando', %s, 2, NOW() - INTERVAL 1 HOUR, NOW() - INTERVAL 1 HOUR)", (jid, tipo))
        await main.recuperar_jobs_travados()
        await esperar_tarefas()
        checa(sorted(disparos) == [("curriculo", "j-rec-cv"), ("plano", "j-rec-plano")], f"disparos: {sorted(disparos)}")
        st, erro, _ = await job("j-rec-xyz")
        checa(st == "erro" and "desconhecido" in (erro or ""), "tipo desconhecido vira erro, nunca plano")

        print("\n== Sem a coluna tipo correta, todo job é plano (comportamento antigo) ==")
        main.JOBS_TEM_TIPO = False
        candidatos = await main._candidatos("id = %s", ("j-rec-cv",))
        checa(candidatos == [("j-rec-cv", "u-rec", "plano")], f"candidatos: {candidatos}")
    finally:
        main.processar_resultado_ia_db, main.processar_curriculo_db = plano_orig, cv_orig
        main.JOBS_TEM_TIPO = True


# ══════════════════════════════════════════════════════════════════════════════
async def cenario_admin():
    print("\n== Admin conta e lista só plano ==")
    await zerar()
    await criar_aluno("u-admin", com_plano=False)
    await sql("INSERT INTO jobs (id, usuario_id, status, tipo) VALUES "
              "('j-adm-plano', 'u-admin', 'concluido', 'plano'), ('j-adm-cv', 'u-admin', 'concluido', 'curriculo')")
    dados = await main.admin_dados(senha=main.ADMIN_SECRET)
    checa(dados["metricas"]["jobs_concluidos"] == 1, f"jobs_concluidos: {dados['metricas']['jobs_concluidos']}")
    checa([j["id"] for j in dados["jobs"]] == ["j-adm-plano"], f"lista: {[j['id'] for j in dados['jobs']]}")


async def main_teste():
    c = await conectar()
    async with c.cursor() as cur:
        await cur.execute(f"DROP DATABASE IF EXISTS {BANCO}")
        await cur.execute(f"CREATE DATABASE {BANCO}")
    c.close()
    main.db_pool = await aiomysql.create_pool(host="127.0.0.1", port=3306, user="root", password=ROOT_PASSWORD,
                                              db=BANCO, autocommit=True, charset="utf8mb4")
    try:
        await cenario_migracao()
        await main.criar_tabelas()
        await cenario_flags()
        await cenario_barreiras()
        await cenario_fluxo_completo()
        await cenario_limpeza()
        await cenario_recuperacao()
        await cenario_admin()
    finally:
        await esperar_tarefas()
        main.db_pool.close()
        await main.db_pool.wait_closed()
        await sql(f"DROP DATABASE IF EXISTS {BANCO}", db=None)
        await sql(f"DROP DATABASE IF EXISTS {BANCO_MIG}", db=None)

    print(f"\n{'TUDO OK' if falhas == 0 else f'{falhas} FALHA(S)'}")
    sys.exit(1 if falhas else 0)

asyncio.run(main_teste())
