# Template de Coleta de Métricas (DOC)

Repositório template para a **coleta automatizada de métricas brutas** dos repositórios de uma turma de EPS.
Toda a configuração do semestre fica isolada em [`coleta.yml`](coleta.yml), sem necessidade de instalar workflows nos repositórios alvo.

## O que é coletado

A lista completa e documentada de métricas fica centralizada em [`coleta/catalogo.py`](coleta/catalogo.py) — ele funciona ao mesmo tempo como **documentação viva** e **fonte de verdade** dos coletores. Exemplos do formato dos JSONs gerados estão em [`data-example/`](data-example/).

| Fonte | Onde grava | O que coleta |
| --- | --- | --- |
| **GitHub** | `coleta/data/github/` | Execuções de CI (`runs`), issues/PRs (`issues`) e commits com arquivos alterados (`commits`) |
| **SonarCloud** | `coleta/data/sonar/` | Métricas atuais, série histórica, Quality Gate, issues graves e medidas por arquivo |
| **Releases** | `coleta/data/releases/` | Métricas brutas do SonarCloud por release (`<repo>/<tag>.json`), com identificação explícita de release (`tipo: "release"`, `tag`, `commit_tag`, `confere`) |
| **ZenHub** | `coleta/data/zenhub/velocity/` | Sprints, issues, mudanças de escopo, backlog e transferências de pipeline |

Todas as fontes rodam diariamente às **23:59 (Brasília)** via [`.github/workflows/coleta-dados.yml`](.github/workflows/coleta-dados.yml) ou sob demanda em **Actions > Coleta de dados > Run workflow**.

## Como configurar para uma nova turma

1. **Crie o repositório da turma:** *Use this template > Create a new repository*.
2. **Edite [`coleta.yml`](coleta.yml):**
   - Preencha `organizacao`, `prefixo_repositorios`, `repositorios`, `sonar` e `semestre`.
   - Ative (`ativo: true`) apenas as fontes que a turma vai utilizar (no template todas vêm desligadas por padrão).
3. **Configure os Secrets no GitHub** (*Settings > Secrets and variables > Actions*):
   - `SONAR_TOKEN`: necessário se `fontes.sonar.ativo: true` ou `fontes.releases.ativo: true` (dispensável apenas para projetos públicos sem restrição).
   - `ZENHUB_API_KEY`: necessário se `fontes.zenhub.ativo: true`.
   - `GITHUB_TOKEN`: já é fornecido automaticamente pelo GitHub Actions.

> O arquivo [`coleta.yml`](coleta.yml) é validado automaticamente por [`coleta/core/config_coleta.py`](coleta/core/config_coleta.py) (Pydantic). Se houver chave digitada errada ou data inválida, a pipeline falha imediatamente indicando o campo.

## Processo para Releases

A coleta de releases não exige nenhum workflow nos repositórios alvo: ela consulta as releases publicadas (`v*`) a partir de `semestre.inicio` e grava o retrato bruto do SonarCloud em `coleta/data/releases/<repo>/<tag>.json`.

Como o SonarCloud mantém apenas a última análise da branch:
- **Após concluir uma release**, é indicado disparar a coleta manualmente (**Actions > Coleta de dados > Run workflow**); **ou**
- **Combinar no processo da equipe** que novas alterações de código só entrem no dia seguinte ao lançamento da release (depois da execução diária das 23:59).

Se um novo commit for analisado antes da coleta, o arquivo ainda é salvo, mas com `"confere": false` e um aviso no resumo da execução.

## Como adicionar novas métricas

Abra [`coleta/catalogo.py`](coleta/catalogo.py) e adicione uma nova entrada na lista correspondente (por exemplo, uma nova `MetricaSonar` em `METRICAS_SONAR` com os escopos desejados — incluindo `"release"` — ou um novo `CampoGithub` em `CAMPOS_GITHUB_RUNS`). Na próxima execução, o coletor passa a coletar a nova métrica automaticamente.

## Desenvolvimento local

Requer Python 3.12+ e [`uv`](https://docs.astral.sh/uv/):

```bash
uv sync
uv run ruff check .
uv run pytest
uv run python -m coleta fontes
```

## Estrutura

```text
coleta.yml                   configuração da turma (único arquivo editado por semestre)
data-example/                exemplos anonimizados dos JSONs gerados por cada fonte
.github/workflows/
  coleta-dados.yml           pipeline diária e manual de coleta
coleta/
  catalogo.py                catálogo central de métricas (documentação + fonte de verdade)
  core/                      validação de config (config_coleta.py), HTTP, alertas e saneamento
  fontes/                    coletores isolados por fonte (github, sonar, releases, zenhub)
  data/                      dados coletados pela pipeline
tests/                       suíte pytest
```
