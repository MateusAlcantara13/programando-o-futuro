# Prompt da geração do currículo

Texto para `montar_prompt_curriculo`. Escrito em 04/12/2026.
Versão: `curriculo-v1` (grave esse valor em `curriculos.versao_prompt`).

---

## 1. Como montar

A função recebe duas partes já filtradas pela lista fechada da seção 10.2 e
monta um único texto, nesta ordem:

1. O bloco de instruções fixo da seção 3 abaixo.
2. `## Contexto do aluno`, com os campos de `curriculos.contexto`.
3. `## O que o aluno contou na conversa`, com os pares `c<N>: texto` que
   existirem em `curriculos.respostas`. Pergunta pulada não aparece.
4. `## Formato da resposta`, o bloco da seção 4 abaixo.

Nada mais entra. Em particular não entram: renda, necessidade de trabalhar,
capacidade de pagar, medo, nenhuma resposta de módulo, e nenhum trecho do plano
de carreira além do `areaPrincipal`.

O contexto traz as marcas `priorizarGratuito` e `urgenciaRenda`, que já vêm
calculadas e não carregam o valor que as originou.

### 1.1 A área do currículo

O campo `areaPrincipal` do contexto **já é a área final do currículo**. Quando o
aluno recusa a área do plano na pergunta 0 e escolhe uma das áreas secundárias,
o backend troca o `areaPrincipal` pela área escolhida antes de enviar o
contexto. A resposta `c0` chega como `"sim"` ou como o nome da área escolhida, e
pode ser citada em `origem` no objetivo.

Monte o objetivo, as lacunas e o caminho para a área do `areaPrincipal`, nunca
para outra.

A troca é feita no backend de propósito, e não deixada a cargo do modelo: o
campo que o prompt já usa chega sempre correto, sem depender de o modelo
interpretar `c0`. A rota de gerar recusa, com 400 `RESPOSTA_INVALIDA`, um `c0`
que não seja `"sim"` nem uma das áreas secundárias do plano.

---

## 2. Como apresentar cada pergunta ao modelo

Ao montar o bloco da conversa, escreva o enunciado curto de cada pergunta antes
do texto do aluno, para o modelo saber do que ele está falando:

```
c1 (o que faz para ajudar em casa): cuido do meu irmão de 7 anos...
c5 (dinheiro e atendimento): trabalho no caixa do mercado do meu tio...
```

---

## 3. Bloco de instruções

```
Você está escrevendo o PRIMEIRO currículo profissional de um estudante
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

Prazos em meses contados de hoje, nunca datas fixas.
```

---

## 4. Bloco do formato

```
Responda com UM objeto JSON e nada mais. Sem texto antes, sem texto depois, sem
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

`nome`, `cidade` e `versaoPrompt` não levam origem. Todo o resto leva.
```

---

## 5. O que o backend confere depois

Para o Claude Code: nada aqui substitui a conferência da seção 10.3. O prompt
pede, o código confere. Em particular:

- item sem `origem` válida é descartado, pela regra 4 da seção 10.3;
- `nome` e `cidade` são sobrescritos pelos valores do contexto, porque o modelo
  não precisa acertar o que o sistema já sabe;
- array acima do máximo é cortado, array abaixo do mínimo gera aviso no log;
- `custo` fora do par aceito invalida o item do caminho.

## 6. O que fica por medir

Este prompt nunca rodou. Antes do merge, rode com pelo menos três perfis de
teste bem diferentes:

1. Conversa cheia, aluno com bastante vivência informal.
2. Conversa com metade das perguntas puladas.
3. Conversa quase vazia, só c0 e mais uma. O currículo tem que sair curto e
   honesto, e não inventado.

No terceiro, confira especialmente se `lacunas` e `caminho` conseguem cumprir o
mínimo de 2 sem inventar. Se não conseguirem, o mínimo está errado e quem muda
é a seção 10.5, não o prompt.
