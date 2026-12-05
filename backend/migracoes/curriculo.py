"""Migração do currículo: coluna `jobs.tipo` e tabela `curriculos`.

Roda sozinha no startup (ver init_db em main.py) e também pode ser executada
à mão, a partir da pasta backend/:

    python -m migracoes.curriculo

É idempotente: cada passo consulta o information_schema antes de alterar
qualquer coisa, então rodar várias vezes deixa o banco no mesmo estado.

DIFERENTE DAS OUTRAS TRÊS MIGRAÇÕES, ESTA É TOLERANTE, DE PROPÓSITO.
As outras sobem a exceção e impedem a aplicação de iniciar, porque o código
que já existe depende delas. Nada que já existe depende desta: se ela
falhar, a aplicação sobe com o currículo desligado (rotas de currículo
respondendo 503), e quem chama (init_db) captura a exceção só em volta dela.

Por isso esta função levanta a exceção normalmente e quem decide tolerar é
main.py. Assim o script manual mostra o erro de verdade.

Duas perguntas diferentes, duas verificações diferentes (decisão de
04/12/2026):
- verificar_jobs_tipo: a coluna jobs.tipo existe e está correta? É o que a
  recuperação de job e a contagem do admin consultam. A coluna pode ter
  vindo de um deploy anterior mesmo com a migração falhando nesta subida, e
  nesse caso pode existir job de currículo em 'processando' que precisa ser
  recuperado como currículo, nunca como plano.
- verificar_tabela_curriculos: a tabela existe com as colunas e chaves que o
  código usa? Junto com a migração ter rodado sem erro nesta subida, é o que
  liga as rotas.

Por que ler o charset e a collation reais de usuarios.id e jobs.id:
chave estrangeira em coluna de texto só é aceita se as duas colunas tiverem
o mesmo charset e a mesma collation. O banco do Aiven e o MySQL local podem
ter padrões diferentes (utf8mb4_0900_ai_ci, utf8mb4_general_ci, ...), e uma
tabela criada antes de uma troca de padrão guarda a collation antiga. Ler o
valor real da coluna referenciada evita que o CREATE TABLE falhe num banco
e passe no outro.
"""
import logging
import re

logger = logging.getLogger(__name__)

COMO_RESOLVER = (
    "O que fazer: (1) procure neste log as linhas que começam com 'migracao curriculo' "
    "para ver qual passo falhou e a mensagem do MySQL; (2) corrija a causa e rode a "
    "migração à mão, na pasta backend/, com: python -m migracoes.curriculo ; "
    "(3) reinicie a aplicação. Enquanto isso, o resto do sistema funciona normalmente "
    "e só o currículo fica desligado."
)

# Colunas que o código lê ou grava em curriculos. A verificação confere que
# todas existem; o tipo exato de cada uma é responsabilidade do CREATE abaixo.
COLUNAS_CURRICULOS = (
    "id", "usuario_id", "job_id", "respostas", "contexto", "resultado",
    "versao_prompt", "criado_em", "atualizado_em",
)

# Nome de charset e collation só tem letras, números e sublinhado. Eles
# entram no CREATE TABLE por formatação de texto (o MySQL não aceita
# parâmetro nessa posição), então são conferidos antes.
_NOME_SEGURO = re.compile(r"^[A-Za-z0-9_]+$")


class MigracaoCurriculoFalhou(RuntimeError):
    """A migração do currículo não conseguiu deixar o banco no estado esperado."""


async def _tabela_existe(cur, tabela: str) -> bool:
    await cur.execute(
        "SELECT COUNT(*) FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
        (tabela,),
    )
    (total,) = await cur.fetchone()
    return total > 0


async def _coluna(cur, tabela: str, coluna: str):
    """(DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, IS_NULLABLE, COLUMN_DEFAULT, CHARACTER_SET_NAME, COLLATION_NAME) ou None."""
    await cur.execute(
        "SELECT DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, IS_NULLABLE, COLUMN_DEFAULT, "
        "CHARACTER_SET_NAME, COLLATION_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s",
        (tabela, coluna),
    )
    return await cur.fetchone()


def _default_sem_aspas(valor) -> str:
    # O MySQL 8 devolve o default de texto sem aspas ('plano'), mas versões e
    # modos diferentes já devolveram com aspas. Aceita os dois.
    texto = "" if valor is None else str(valor)
    return texto.strip("'")


def _jobs_tipo_correta(info) -> bool:
    if info is None:
        return False
    tipo, tamanho, nulo, default, _, _ = info
    return (
        str(tipo).lower() == "varchar"
        and int(tamanho or 0) >= 20
        and nulo == "NO"
        and _default_sem_aspas(default) == "plano"
    )


async def _charset_collation(cur, tabela: str, coluna: str) -> tuple:
    info = await _coluna(cur, tabela, coluna)
    if info is None:
        raise MigracaoCurriculoFalhou(f"migracao curriculo: a coluna {tabela}.{coluna} não existe")
    charset, collation = info[4], info[5]
    if not charset or not collation:
        raise MigracaoCurriculoFalhou(
            f"migracao curriculo: {tabela}.{coluna} não é coluna de texto (charset/collation ausentes)"
        )
    for nome in (charset, collation):
        if not _NOME_SEGURO.match(nome):
            raise MigracaoCurriculoFalhou(
                f"migracao curriculo: charset/collation inesperado em {tabela}.{coluna}"
            )
    return charset, collation


async def _migrar_jobs_tipo(cur):
    info = await _coluna(cur, "jobs", "tipo")
    if info is None:
        # NOT NULL com DEFAULT: as linhas existentes recebem 'plano' no próprio
        # ALTER, e o código antigo, que não conhece a coluna, continua
        # inserindo job de plano sem dizer o tipo.
        await cur.execute("ALTER TABLE jobs ADD COLUMN tipo VARCHAR(20) NOT NULL DEFAULT 'plano'")
        logger.info("migracao curriculo jobs.tipo: coluna criada, jobs existentes ficaram com 'plano'")
        return
    if _jobs_tipo_correta(info):
        logger.info("migracao curriculo jobs.tipo: coluna já existe e está correta, nada a fazer")
        return
    # Existe, mas diferente do esperado. Não corrige sozinha: um MODIFY numa
    # coluna que alguém criou à mão pode apagar informação. Falha e avisa.
    raise MigracaoCurriculoFalhou(
        "migracao curriculo jobs.tipo: a coluna existe mas não é VARCHAR(20) NOT NULL DEFAULT 'plano'. "
        "Não foi alterada automaticamente. " + COMO_RESOLVER
    )


async def _migrar_tabela_curriculos(cur):
    if await _tabela_existe(cur, "curriculos"):
        logger.info("migracao curriculo curriculos: tabela já existe, nada a fazer")
        return
    cs_usuario, col_usuario = await _charset_collation(cur, "usuarios", "id")
    cs_job, col_job = await _charset_collation(cur, "jobs", "id")
    # usuario_id VARCHAR(36) com FK para usuarios(id): o banco recusa o que
    # não bate. É isso, e não uma contagem em Python, que protege contra o
    # erro que aconteceu no mapa_progresso (INT guardando UUID).
    await cur.execute(
        f"""CREATE TABLE curriculos (
            id INT AUTO_INCREMENT PRIMARY KEY,
            usuario_id VARCHAR(36) CHARACTER SET {cs_usuario} COLLATE {col_usuario} NOT NULL,
            job_id VARCHAR(36) CHARACTER SET {cs_job} COLLATE {col_job} NULL,
            respostas JSON NOT NULL,
            contexto JSON NOT NULL,
            resultado JSON NULL,
            versao_prompt VARCHAR(20) NOT NULL,
            criado_em DATETIME DEFAULT CURRENT_TIMESTAMP,
            atualizado_em DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_curriculos_usuario (usuario_id),
            CONSTRAINT fk_curriculos_usuario FOREIGN KEY (usuario_id)
                REFERENCES usuarios(id) ON DELETE CASCADE,
            CONSTRAINT fk_curriculos_job FOREIGN KEY (job_id)
                REFERENCES jobs(id) ON DELETE SET NULL
        )"""
    )
    logger.info(
        f"migracao curriculo curriculos: tabela criada (usuario_id {cs_usuario}/{col_usuario}, "
        f"job_id {cs_job}/{col_job})"
    )


async def migrar_curriculo(conn):
    """Aplica os dois passos. Levanta exceção se algum falhar; main.py decide tolerar."""
    async with conn.cursor() as cur:
        for tabela in ("usuarios", "jobs"):
            if not await _tabela_existe(cur, tabela):
                raise MigracaoCurriculoFalhou(
                    f"migracao curriculo: a tabela {tabela} não existe. "
                    "No startup ela é criada por criar_tabelas() antes desta migração. " + COMO_RESOLVER
                )
        try:
            await _migrar_jobs_tipo(cur)
            await _migrar_tabela_curriculos(cur)
        except MigracaoCurriculoFalhou:
            raise
        except Exception as e:
            logger.error(f"migracao curriculo: falhou com {type(e).__name__}: {e}. {COMO_RESOLVER}")
            raise


async def verificar_jobs_tipo(conn) -> bool:
    """A coluna jobs.tipo existe e está como o código espera. Não levanta exceção."""
    async with conn.cursor() as cur:
        return _jobs_tipo_correta(await _coluna(cur, "jobs", "tipo"))


async def _chave_estrangeira(cur, coluna: str, tabela_ref: str, regra_delete: str) -> bool:
    await cur.execute(
        "SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE k "
        "JOIN information_schema.REFERENTIAL_CONSTRAINTS r "
        "  ON r.CONSTRAINT_SCHEMA = k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME = k.CONSTRAINT_NAME "
        "WHERE k.TABLE_SCHEMA = DATABASE() AND k.TABLE_NAME = 'curriculos' "
        "  AND k.COLUMN_NAME = %s AND k.REFERENCED_TABLE_NAME = %s AND r.DELETE_RULE = %s",
        (coluna, tabela_ref, regra_delete),
    )
    (total,) = await cur.fetchone()
    return total > 0


async def verificar_tabela_curriculos(conn) -> list:
    """Lista de problemas encontrados na tabela curriculos. Vazia quer dizer pronta para uso."""
    problemas = []
    async with conn.cursor() as cur:
        if not await _tabela_existe(cur, "curriculos"):
            return ["a tabela curriculos não existe"]
        for coluna in COLUNAS_CURRICULOS:
            if await _coluna(cur, "curriculos", coluna) is None:
                problemas.append(f"a coluna curriculos.{coluna} não existe")
        if not await _chave_estrangeira(cur, "usuario_id", "usuarios", "CASCADE"):
            problemas.append("falta a chave estrangeira curriculos.usuario_id -> usuarios(id) ON DELETE CASCADE")
        if not await _chave_estrangeira(cur, "job_id", "jobs", "SET NULL"):
            problemas.append("falta a chave estrangeira curriculos.job_id -> jobs(id) ON DELETE SET NULL")
    return problemas


async def _executar_manual():
    # Importado aqui dentro para que importar este módulo a partir de main.py
    # não gere import circular.
    from main import criar_pool

    pool = await criar_pool()
    try:
        async with pool.acquire() as conn:
            await migrar_curriculo(conn)
            tipo_ok = await verificar_jobs_tipo(conn)
            problemas = await verificar_tabela_curriculos(conn)
        logger.info(f"migracao curriculo: jobs.tipo {'ok' if tipo_ok else 'COM PROBLEMA'}")
        if problemas:
            logger.error("migracao curriculo: tabela com problema: " + "; ".join(problemas))
        else:
            logger.info("migracao curriculo: tabela curriculos ok")
    finally:
        pool.close()
        await pool.wait_closed()


if __name__ == "__main__":
    import asyncio

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    asyncio.run(_executar_manual())
