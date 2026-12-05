# Escopo — Geração do primeiro currículo

Decidido em 04/12/2026 por Mateus Alcantara. Documento escrito às 20h20 do
mesmo dia, reconstruindo o que foi combinado durante a tarde.

> **Mateus, confira antes de passar adiante.** Isto foi montado a partir da
> conversa, não de um documento que já existisse. Se alguma coisa aqui não
> for o que você aprovou, corrija antes de o Claude Code começar.

> **Decisões de 04/12/2026 valem sobre este texto.** Dez decisões tomadas
> depois de este documento ser escrito estão na seção 11, no fim. Onde elas
> contradizem o texto das seções 1 a 10, vale a seção 11.

---

## 1. O que é

O aluno de escola pública nunca teve emprego formal, mas tem vivência: ajuda
no comércio da família, cuida de irmão, conserta celular dos amigos, lidera clã
em jogo, mexe no caixa, organiza rifa da igreja. O sistema traduz isso em
competências que o mercado entende e devolve três coisas:

1. Um currículo pronto, com a vivência informal escrita em linguagem
   profissional, sem inventar nada que o aluno não tenha dito.
2. Os pontos que a área dele mais valoriza e que ele ainda não tem, nomeados
   sem rodeio.
3. Um caminho curto para cobrir o que falta, ancorado na realidade que ele já
   informou nas 22 perguntas: cidade, transporte, renda, tempo disponível.

## 2. Por que entrou no escopo

Funcionalidade nova fora do `ROADMAP.md` está na lista de coisas decididas
contra. Mateus reabriu essa decisão em 04/12/2026, de forma explícita e
repetida, dizendo que quer "o sistema completo". A decisão entra no registro do
`ROADMAP.md` dentro do próprio PR, com a data, e com a observação de que ela
toma o lugar de outra tarefa ainda a definir, já que o semestre fecha em 13/12.

Vale registrar junto: esta é a mesma ideia central do projeto PrimeiroDegrau,
do próprio Mateus. Se os dois viram um só, é decisão de produto que ele ainda
não tomou.

---

## 3. Arquitetura — decisões não negociáveis

### 3.1 Reusa a infraestrutura de jobs

Geração assíncrona pelo mesmo caminho do plano, com polling no front. **Não
faça chamada síncrona na requisição:** foi exatamente a concorrência que fez 11
gerações falharem na validação de maio.

### 3.2 `jobs` ganha a coluna `tipo`

Hoje a tabela `jobs` não tem `tipo`, e por isso a recuperação de job travado
(`_reenfileirar`) chama `processar_resultado_ia_db` fixo. Sem a coluna, um job
de currículo interrompido pela hibernação do Render voltaria como geração de
plano e **sobrescreveria o perfil do aluno**.

Portanto:

- `jobs.tipo VARCHAR(20) NOT NULL DEFAULT 'plano'`. As linhas existentes
  recebem `'plano'`, e o código antigo continua funcionando porque ignora a
  coluna.
- A recuperação escolhe a função pelo `tipo`.
- O painel admin passa a contar só `tipo='plano'`, para não inflar o número de
  planos gerados.

**Aviso obrigatório no PR:** se isto um dia for para produção e precisar de
rollback, o código antigo vai pegar job de currículo em `processando` e gerar um
plano no lugar. Antes de qualquer rollback, esses jobs precisam ser marcados
como erro.

### 3.3 Uma chamada à API por currículo

Não várias, não um agente com passos. Custo e concorrência precisam continuar
previsíveis. Isso também é coerente com a decisão de agosto que mantém árvore de
agentes fora do escopo.

### 3.4 Semáforo próprio

Separado dos dois que já existem (`IA_MAX_CONCORRENTES` e
`IA_MAX_CONCORRENTES_LISTA`), para que uma fila de currículo não trave a geração
de plano.

### 3.5 Teto de tokens em variável

`MAX_TOKENS_CURRICULO`, lida com `_inteiro_positivo`, seguindo o padrão do
PR #29, com a conta do padrão no `.env.example`. Nada de número fixo no código.

Lembrar: o modelo agora é o `claude-sonnet-5-5`, definido pela variável
`ANTHROPIC_MODEL` no Render. Ele raciocina por padrão, e os tokens de raciocínio
saem do mesmo orçamento de `max_tokens`. Foi isso que cortou a geração do plano
em 04/12 e exigiu o PR #29.

### 3.6 Migração

Idempotente, guardada por estado do dado, consultando o `information_schema`
antes de alterar qualquer coisa. Ela **não pode impedir a aplicação de subir**:
a exceção é capturada só em volta dela, o erro vai para o log, e a aplicação
sobe com o currículo desligado, com as rotas de currículo respondendo 503.

As três migrações que já existem fazem o contrário de propósito, porque o código
antigo depende delas. Esta pode ser tolerante porque nada que já existe depende
dela.

### 3.7 Exportação

PDF pelo print do navegador, com folha de estilo de impressão. Sem dependência
nova.

---

## 4. Schema

### 4.1 `jobs`

| Campo | Tipo | Para quê |
|---|---|---|
| `tipo` | `VARCHAR(20) NOT NULL DEFAULT 'plano'` | Distingue plano de currículo na recuperação e no admin |

### 4.2 Tabela nova `curriculos`

| Campo | Tipo | Para quê |
|---|---|---|
| `id` | `INT AUTO_INCREMENT PK` | Igual a `perfis` |
| `usuario_id` | `VARCHAR(36) NOT NULL UNIQUE`, FK `usuarios(id)` `ON DELETE CASCADE` | Um currículo por aluno; gerar de novo sobrescreve. Apagar o aluno apaga o currículo |
| `job_id` | `VARCHAR(36) NULL`, FK `jobs(id)` `ON DELETE SET NULL` | O job da última geração |
| `respostas` | `JSON NOT NULL` | O que o aluno respondeu na conversa, `{pergunta_id: texto}`. Pergunta pulada fica de fora |
| `contexto` | `JSON NOT NULL` | Cópia do que veio do questionário no momento da geração. Se ele refizer o teste, o rastreio do currículo antigo continua batendo |
| `resultado` | `JSON NULL` | `curriculo`, `lacunas` e `caminho`. Cada item traz `origem: [ids das perguntas]` |
| `versao_prompt` | `VARCHAR(20) NOT NULL` | Para saber qual prompt gerou cada currículo, útil na rubrica de qualidade |
| `criado_em` / `atualizado_em` | `DATETIME` | Igual a `perfis` |

O `status` fica só em `jobs`, sem cópia na tabela nova.

Sobre o `VARCHAR(36)`: ele, com a chave estrangeira apontando para
`usuarios.id`, é o que protege contra o erro do `mapa_progresso`, porque o banco
recusa o que não bate. Contagem em Python ajuda, mas não é o que protege.

---

## 5. A entrada é conversa, não formulário

Uma pergunta por tela, com exemplos concretos, barra de progresso e botão
"pular". O texto não assume gênero. O aluno não redigita nada que o sistema já
sabe.

| # | Pergunta | Exemplos a mostrar |
|---|---|---|
| 0 | Confirmação da área, sem digitar nada: "Vamos montar pensando em: *[área]*. Está certo?" | Toca em "sim" ou escolhe outra |
| 1 | O que você faz para ajudar em casa? | cuidar de irmão ou avó, ajudar no comércio da família, fazer as compras |
| 2 | Já fez bico, venda ou serviço? | vender doce ou geladinho, ajudar no salão, fazer entrega, faxina |
| 3 | Te procuram para quê? | consertar celular, formatar computador, explicar matéria, editar vídeo |
| 4 | Grupos: igreja, time, grêmio, projeto, clã em jogo. O que você faz lá? | organizar rifa, liderar clã, ajudar no grupo de jovens |
| 5 | Dinheiro e atendimento | mexer no caixa, anotar fiado, atender no balcão, responder cliente no WhatsApp |
| 6 | Organizou ou liderou alguma coisa? | festa, campeonato, vaquinha, trabalho em grupo |
| 7 | Aprendeu por conta própria | curso online, YouTube, Excel, idioma |
| 8 | Ferramentas que sabe usar | Canva, CapCut, Excel, maquininha de cartão, ferramenta de oficina |
| 9 | Escola: algum destaque? | monitoria, olimpíada, feira de ciências |
| 10 | Horário disponível | manhã, tarde, noite, fim de semana |

### 5.1 De onde vem a área — **correção importante**

A área **não** vem das perguntas 14 e 18 do questionário. A 14 só mede o quanto
o aluno está decidido (opções A a D), e a 18 é autopercepção de aptidão. Nenhuma
das duas devolve a área recomendada.

A área correta é o **`areaPrincipal`, produzido pela IA e guardado em
`perfis.dados`**. É de lá que o painel admin já lê.

**Se o aluno não tiver perfil gerado, o currículo não abre.** Sem plano não há
área, e o currículo passaria a inventar uma. Bloqueia a entrada e manda o aluno
fazer o teste primeiro.

### 5.2 O que vem do questionário e não é perguntado de novo

Nome (1), cidade (3), escolaridade (4), renda (7), necessidade de trabalhar (8),
transporte (11), prazo (12), experiência (19) e aprendizado por conta própria
(20).

Textos livres aproveitáveis: a pergunta **14** ("qual curso ou área você está
pesquisando") e a **19** ("conta um pouco dessa experiência"). A pergunta 20
**não** tem campo de texto livre.

---

## 6. Privacidade — o que nunca entra

A renda orienta o caminho, por exemplo priorizando curso gratuito, e **nunca
aparece no texto do currículo**.

Além dela, o questionário coleta dados que não podem chegar perto do currículo,
das lacunas nem do caminho:

- limitação física e de saúde (módulo 4, pergunta 3);
- crença religiosa (módulo 4, pergunta 4);
- o maior medo ou bloqueio do aluno (pergunta 21).

Isso precisa estar **proibido explicitamente no prompt e barrado no código** que
monta o contexto enviado à IA. Não dependa de o modelo ter bom senso.

O telefone não é gravado no banco. A página de impressão tem um campo editável,
preenchido na hora de imprimir. Assim o sistema não guarda mais um dado pessoal
de menor de idade.

---

## 7. Proibição de invenção

O prompt proíbe inventar, e o backend confere o que voltou. Cada linha do
currículo tem de citar em `origem` pelo menos uma pergunta que o aluno de fato
respondeu. A linha que não cita é descartada e registrada no log. Se sobrar
pouca coisa, o currículo sai curto e honesto, não inflado.

---

## 8. Validação e publicação

A migração tira este PR da exceção de validação local registrada no
`CLAUDE.md`, porque rollback não desfaz alteração de esquema. Portanto:

- o PR é construído e fica aberto, **sem merge**;
- o merge só acontece depois de a migração rodar contra MySQL local;
- a máquina usada em 04/12 não tinha Python com pip nem Docker funcionando, então
  o ambiente local é pré-requisito e é a primeira tarefa depois da feira.

---

## 9. Áreas de outras pessoas

Pela regra do `CLAUDE.md`, ninguém altera área de outro sem avisar.

- A migração e o esquema são área do **Ricardo**.
- As páginas, o JavaScript e os estilos são área do **Yago**.

Mateus é o responsável técnico e autorizou. Avisar os dois antes do PR é
decisão dele, e o `ROADMAP.md` pede o aviso.

---

## 10. Schema do resultado e convenção de `origem`

Definido em 04/12/2026. Esta seção é contrato entre o back e o front: mudança de
campo exige aviso no grupo e atualização deste documento no mesmo pull request,
pela mesma regra que já vale para o JSON do plano.

### 10.1 Convenção dos identificadores de origem

Todo item gerado cita em `origem` um ou mais identificadores. Só existem duas
famílias:

| Prefixo | Significado | Faixa válida |
|---|---|---|
| `c0` … `c10` | Pergunta da conversa do currículo | `c0` a `c10`, conforme a seção 5 |
| `q1` … `q22` | Pergunta do teste inicial | `q1` a `q22` |

**Nenhum outro prefixo é válido.** Em particular, as perguntas dos módulos
(`m01` a `m04`) **não** são origem possível, porque é lá que estão saúde e
crença religiosa.

### 10.2 A lista de origens permitidas é o controle de privacidade

O backend mantém uma **lista fechada** de ids aceitáveis. A pergunta que o
código faz é sempre "este id está na lista de permitidos?", nunca "este id está
na lista de proibidos?". Assim, um id novo que ninguém previu também é recusado,
em vez de passar por não constar da lista de exceções.

Ficam de fora da lista:

- **`q7`** — renda familiar. Ver a seção 10.7: ela não é só não citável, ela
  nem chega ao modelo.
- **`q8`** — necessidade de trabalhar para se sustentar. Mesmo tratamento.
- **`q21`** — maior medo ou bloqueio.
- **qualquer `m…`** — os módulos, onde estão limitação física e de saúde
  (módulo 4, pergunta 3) e crença religiosa (módulo 4, pergunta 4).

São duas barreiras, nesta ordem:

1. **A montagem do contexto só lê do banco as respostas cujos ids estão na
   lista.** O que é proibido não chega ao prompt, então não há o que vazar.
2. **A conferência do resultado descarta o item que cite algum id fora da
   lista**, e grava o descarte no log.

A primeira barreira é a que protege. A segunda é rede de segurança, e sozinha
ela não bastaria: ela pega a citação de um dado proibido, não o dado aparecendo
no texto. É por isso que a seção 10.7 existe.

### 10.3 Regra de descarte

Para cada item gerado:

1. `origem` ausente, vazia ou não sendo lista de strings → descarta.
2. Algum id fora do formato `c<0-10>` ou `q<1-22>` → descarta.
3. Algum id na lista de proibidos (`q7`, `q21`, qualquer `m…`) → descarta.
4. Algum id que o aluno não respondeu de fato, incluindo pergunta da conversa
   que ele pulou → descarta.

O log registra quantos itens foram descartados e por qual regra, nunca o texto
descartado, porque ele repete o que o aluno escreveu.

Se sobrar pouca coisa, o currículo sai curto e honesto. Currículo curto não é
erro: é o retrato de quem tem pouca vivência registrada, e inflar seria mentir
no documento que o aluno vai mandar para uma vaga.

### 10.4 Forma do `resultado`

```json
{
  "versaoPrompt": "curriculo-v1",
  "curriculo": {
    "nome": "Lucas",
    "cidade": "Ferraz de Vasconcelos - SP",
    "objetivo": {
      "texto": "Primeira oportunidade em suporte técnico ou programação.",
      "origem": ["q14", "c0"]
    },
    "experiencias": [
      {
        "titulo": "Atendimento e caixa em comércio familiar",
        "periodo": "Fins de semana, desde 2025",
        "descricao": "Atendimento ao cliente, operação de caixa e controle de fiado.",
        "competencias": ["Atendimento ao cliente", "Organização financeira básica"],
        "origem": ["c5", "q19"]
      }
    ],
    "habilidades": [
      { "nome": "Manutenção básica de celular", "origem": ["c3"] }
    ],
    "formacao": [
      {
        "curso": "Ensino Médio",
        "instituicao": "Escola pública",
        "situacao": "Cursando",
        "origem": ["q4"]
      }
    ],
    "cursosLivres": [
      { "nome": "Excel básico, por conta própria", "origem": ["c7", "q20"] }
    ],
    "disponibilidade": { "texto": "Tardes e fins de semana", "origem": ["c10"] }
  },
  "lacunas": [
    {
      "titulo": "Certificação formal em informática",
      "porQueImporta": "É o que o recrutador usa para filtrar currículo sem experiência.",
      "origem": ["q14"]
    }
  ],
  "caminho": [
    {
      "ordem": 1,
      "titulo": "Concluir um curso gratuito de informática com certificado",
      "comoFazer": "Curso online, à noite, pelo celular.",
      "custo": "gratuito",
      "prazo": "2 meses",
      "origem": ["q7", "q11", "c10"]
    }
  ]
}
```

### 10.5 Cardinalidade e limites

| Campo | Mínimo | Máximo |
|---|---|---|
| `experiencias` | 0 | 6 |
| `habilidades` | 0 | 10 |
| `formacao` | 1 | 3 |
| `cursosLivres` | 0 | 6 |
| `lacunas` | 2 | 4 |
| `caminho` | 2 | 5 |

Arrays sem cardinalidade definida foram um dos problemas levantados no
diagnóstico de agosto sobre o schema do plano. Aqui já nascem com limite.

### 10.6 Campos sem origem

Três campos não precisam de `origem`, porque vêm direto do cadastro e do
questionário, sem interpretação da IA: `nome`, `cidade` e `versaoPrompt`.
Todo o resto precisa.

### 10.7 A renda não é escondida do modelo, ela não é enviada

Esta seção corrige a versão anterior deste documento, de 04/12/2026, e o furo
que ela deixava.

A seção 6 diz que a renda orienta o caminho, priorizando curso gratuito. A
primeira versão desta seção resolvia isso proibindo citar `q7` na `origem`.
Isso não basta, e a razão é simples: se o valor da renda chega ao prompt, a
conferência de origem pega a **citação** dela, mas não pega a renda **aparecendo
no texto** de uma descrição. Ficaria dependendo do bom senso do modelo, que é
exatamente o que este documento se propõe a não fazer.

A regra passa a ser: **o valor da renda nunca é enviado ao modelo.** O backend
lê `q7` e `q8` do banco apenas para calcular marcas derivadas, e envia só as
marcas:

| Marca | Tipo | Calculada a partir de | O que faz |
|---|---|---|---|
| `priorizarGratuito` | booleano | `q7` | Faz o `caminho` escolher curso gratuito em vez de pago |
| `urgenciaRenda` | `alta` / `media` / `baixa` | `q8` | Encurta o `caminho` para quem precisa de renda logo |

As marcas não carregam o valor que as originou e não são citáveis como `origem`.
Se uma delas vazar para o texto, o que aparece é "curso gratuito" ou "caminho
mais curto", que não revela nada sobre a vida financeira do aluno.

O exemplo da seção 10.4 cita `q7` na origem de um item do `caminho` de
propósito, para ilustrar a tentação: **aquele item seria descartado pela regra
3**. O modelo justifica a escolha pelo que é visível, como horário disponível e
transporte, nunca pela renda.

### 10.8 Testes obrigatórios das duas barreiras

A parte 3 só fecha com estes dois testes:

1. Um aluno com respostas gravadas em `q7`, `q8`, `q21` e nos módulos. Conferir
   que nenhuma dessas respostas aparece no contexto montado, e que as marcas
   derivadas aparecem no lugar das duas primeiras.
2. Um resultado falso citando `q7`, `q21`, um id de módulo e um id inventado.
   Conferir que os quatro itens são descartados e que o log registra a regra de
   cada descarte, sem o texto.

---

## 11. Decisões de 04/12/2026 que valem sobre as seções anteriores

Tomadas depois de o documento ser escrito e registradas aqui no PR que
implementou o currículo (`fase4/curriculo`). Onde contradizem as seções 1 a
10, valem estas.

1. **`q9` também fica fora da lista de origens permitidas**, junto com `q7`,
   `q8`, `q21` e todos os ids de módulo. As três (`q7`, `q8`, `q9`) alimentam
   a marca `priorizarGratuito`, que liga se QUALQUER uma apontar aperto e só
   desliga com as três na faixa de folga. Resposta ausente ou desconhecida
   também liga. Isso substitui a tabela da seção 10.7, que calculava a marca
   só a partir de `q7`. A lista é fechada e positiva: a pergunta é sempre "está
   na lista de permitidos?". Faixa de folga adotada no código
   (`backend/curriculo.py`, `FOLGA_POR_PERGUNTA`): `q7` = D, `q8` = D,
   `q9` = C ou D. **A conferir pelo Mateus.**
2. **Duas flags.** `JOBS_TEM_TIPO`: a coluna `jobs.tipo` existe e está
   correta; é a que a recuperação de job e a contagem do admin consultam,
   porque a coluna pode ter vindo de um deploy anterior mesmo com a migração
   falhando nesta subida. `CURRICULO_DISPONIVEL`: a migração passou nesta
   subida; é a que as rotas consultam para responder 503.
3. **O que fica gravado da conversa (opção D).** O texto cru fica só enquanto
   o job está vivo. Em estado terminal (`concluido` ou `erro`), o texto é
   trocado pelos ids das perguntas respondidas. Rede de segurança: limpa também
   quando passa de `LIMITE_JOB_TRAVADO_S × (IA_MAX_RECUPERACOES + 1)` contado
   do `jobs.atualizado_em`, nunca do `criado_em`, e limpa a linha com `job_id`
   nulo. A limpeza preserva `curriculos.atualizado_em`. Um job recuperado que
   encontre só os ids termina em erro pedindo para refazer a conversa e nunca
   gera a partir dos ids.
4. **`curriculos.contexto` guarda só o que veio do questionário.** O texto da
   conversa fica só em `curriculos.respostas`, a única coluna que precisa ser
   limpa.
5. **`c0`:** quando o aluno escolhe uma área secundária, o backend troca o
   `areaPrincipal` do contexto antes de montar o prompt. A rota de gerar recusa
   com 400 `RESPOSTA_INVALIDA` um `c0` que não seja `"sim"` nem uma área
   secundária do plano.
6. **Limites:** `MAX_TOKENS_CURRICULO` (padrão 32000) e
   `IA_MAX_CONCORRENTES_CURRICULO` (padrão 2), lidos com `_inteiro_positivo`.
   O currículo usa o mesmo `IA_TIMEOUT_S` do plano, sem variável própria.
7. **Gerar de novo zera o resultado anterior.** O front guarda as respostas na
   tela enquanto a página está aberta, para o aluno reenviar sem redigitar.
8. **Religião:** os exemplos da conversa não citam igreja nem grupo de jovens.
   Usam "grupo da comunidade", "projeto do bairro" e "time". Isso substitui os
   exemplos da pergunta 4 da tabela da seção 5. O prompt manda descrever a
   atividade sem nomear a instituição.
9. **Espera no front:** 120 s para o aviso de demora e 360 s de teto, com a
   mensagem final oferecendo atualizar a página. Mesmo padrão de
   `pages/resultado.html` no commit 496b5f6.
10. **As respostas da conversa ficam só na memória da página**, nunca no
    armazenamento do navegador, porque o computador da escola é compartilhado.

### 11.1 Escolhas de implementação que não estavam em nenhum documento

- **Lista de permitidos do questionário:** `q1`, `q3`, `q4`, `q11`, `q12`,
  `q14`, `q19` e `q20`, que é a lista da seção 5.2 menos `q7` e `q8`. A idade
  (`q2`) fica de fora porque o prompt proíbe escrevê-la. Do texto livre, só o
  de `q14` e `q19` entra.
- **A regra 2 da seção 10.3 vem antes da 3.** Um id de módulo (`m04p03`) cai
  na regra 2 (formato inválido), e não na 3. O efeito é o mesmo: descarte.
- **Pergunta 0 é obrigatória** e não tem botão "pular": sem área, o currículo
  não tem para onde apontar.
