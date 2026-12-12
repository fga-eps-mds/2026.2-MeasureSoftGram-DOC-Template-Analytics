"""Catálogo central de métricas coletadas pela pipeline.

Este módulo cumpre dois papéis simultaneamente:
1. **Documentação viva**: lista e descreve todas as métricas brutas coletadas em cada fonte.
2. **Fonte de verdade executável**: os coletores leem diretamente estas listas — adicionar
   uma nova métrica aqui faz a pipeline passar a coletá-la automaticamente.

Não há lógica de cálculo de medidas neste módulo: o foco é exclusivamente a coleta de
dados brutos.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EscopoSonar = Literal["atual", "historico", "arquivo", "release"]


class MetricaSonar(BaseModel):
    """Definição de uma métrica coletada via Web API do SonarCloud."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    chave: str = Field(min_length=1, description="metricKey oficial na API do SonarCloud.")
    descricao: str = Field(min_length=1, description="Significado da métrica bruta.")
    escopos: tuple[EscopoSonar, ...] = Field(
        default=("atual",),
        description=("Onde coletar: 'atual', 'historico', 'arquivo' e/ou 'release' (métricas de release)."),
    )


class CampoGithub(BaseModel):
    """Campo extraído de um objeto retornado pela API REST do GitHub."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    chave: str = Field(min_length=1, description="Nome do campo no JSON da API do GitHub.")
    descricao: str = Field(min_length=1, description="Significado do campo coletado.")


class RecursoColeta(BaseModel):
    """Resumo de alto nível de um conjunto de dados bruto coletado por uma fonte."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fonte: str = Field(min_length=1)
    nome: str = Field(min_length=1)
    destino: str = Field(min_length=1)
    descricao: str = Field(min_length=1)


# ───────────────────────── SonarCloud ─────────────────────────
# Para coletar uma nova métrica do SonarCloud, basta adicionar uma entrada abaixo.

METRICAS_SONAR: tuple[MetricaSonar, ...] = (
    MetricaSonar(
        chave="bugs",
        descricao="Total de bugs detectados pelo SonarCloud.",
        escopos=("atual", "historico"),
    ),
    MetricaSonar(
        chave="vulnerabilities",
        descricao="Total de vulnerabilidades de segurança.",
        escopos=("atual", "historico"),
    ),
    MetricaSonar(
        chave="code_smells",
        descricao="Total de code smells.",
        escopos=("atual", "historico"),
    ),
    MetricaSonar(
        chave="security_hotspots",
        descricao="Pontos de segurança que exigem revisão manual.",
        escopos=("atual", "historico"),
    ),
    MetricaSonar(
        chave="sqale_index",
        descricao="Dívida técnica estimada em minutos.",
        escopos=("atual", "historico"),
    ),
    MetricaSonar(
        chave="sqale_debt_ratio",
        descricao="Razão de dívida técnica (%).",
        escopos=("atual", "release"),
    ),
    MetricaSonar(
        chave="coverage",
        descricao="Cobertura geral de testes (%).",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="line_coverage",
        descricao="Cobertura de linhas (%).",
        escopos=("atual", "historico", "arquivo"),
    ),
    MetricaSonar(
        chave="branch_coverage",
        descricao="Cobertura de branches (%).",
        escopos=("atual", "historico", "arquivo"),
    ),
    MetricaSonar(
        chave="duplicated_lines",
        descricao="Quantidade absoluta de linhas duplicadas.",
        escopos=("atual",),
    ),
    MetricaSonar(
        chave="duplicated_lines_density",
        descricao="Percentual de linhas duplicadas (%).",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="ncloc",
        descricao="Linhas de código não comentadas e não vazias.",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="ncloc_language_distribution",
        descricao="Distribuição de linhas de código por linguagem.",
        escopos=("atual",),
    ),
    MetricaSonar(
        chave="reliability_rating",
        descricao="Nota de confiabilidade (1=A .. 5=E).",
        escopos=("atual", "historico", "release"),
    ),
    MetricaSonar(
        chave="security_rating",
        descricao="Nota de segurança (1=A .. 5=E).",
        escopos=("atual", "historico", "release"),
    ),
    MetricaSonar(
        chave="sqale_rating",
        descricao="Nota de manutenibilidade (1=A .. 5=E).",
        escopos=("atual", "historico"),
    ),
    MetricaSonar(
        chave="alert_status",
        descricao="Status consolidado do Quality Gate.",
        escopos=("atual",),
    ),
    MetricaSonar(
        chave="complexity",
        descricao="Complexidade ciclomática.",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="functions",
        descricao="Quantidade de funções/métodos.",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="files",
        descricao="Quantidade de arquivos analisados.",
        escopos=("atual", "release"),
    ),
    MetricaSonar(
        chave="comment_lines_density",
        descricao="Percentual de linhas comentadas (%).",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="tests",
        descricao="Quantidade de testes unitários executados.",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="test_errors",
        descricao="Quantidade de erros na execução de testes.",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="test_failures",
        descricao="Quantidade de falhas na execução de testes.",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="skipped_tests",
        descricao="Quantidade de testes ignorados.",
        escopos=("arquivo",),
    ),
    MetricaSonar(
        chave="test_success_density",
        descricao="Percentual de sucesso dos testes (%).",
        escopos=("atual", "release"),
    ),
    MetricaSonar(
        chave="test_execution_time",
        descricao="Tempo de execução dos testes (ms).",
        escopos=("atual", "historico", "arquivo", "release"),
    ),
    MetricaSonar(
        chave="violations",
        descricao="Total de violações (issues) abertas.",
        escopos=("atual", "arquivo"),
    ),
    MetricaSonar(
        chave="blocker_violations",
        descricao="Violações de severidade BLOCKER.",
        escopos=("atual", "historico", "arquivo"),
    ),
    MetricaSonar(
        chave="critical_violations",
        descricao="Violações de severidade CRITICAL.",
        escopos=("atual", "historico", "arquivo"),
    ),
)


def metricas_sonar(escopo: EscopoSonar) -> list[str]:
    """Devolve as ``metricKeys`` do SonarCloud registradas para o escopo pedido."""
    return [m.chave for m in METRICAS_SONAR if escopo in m.escopos]


# ───────────────────────── GitHub ─────────────────────────
# Para incluir um novo campo de workflow_runs, basta adicionar uma entrada abaixo.

CAMPOS_GITHUB_RUNS: tuple[CampoGithub, ...] = (
    CampoGithub(chave="id", descricao="Identificador único da execução."),
    CampoGithub(chave="name", descricao="Nome do workflow."),
    CampoGithub(chave="status", descricao="Status da execução (completed, in_progress, etc.)."),
    CampoGithub(chave="conclusion", descricao="Resultado final (success, failure, cancelled, etc.)."),
    CampoGithub(chave="head_branch", descricao="Branch ou tag associada à execução."),
    CampoGithub(chave="event", descricao="Evento gatilho (push, pull_request, schedule, etc.)."),
    CampoGithub(chave="created_at", descricao="Data/hora de criação (UTC)."),
    CampoGithub(chave="run_started_at", descricao="Data/hora de início da execução (UTC)."),
    CampoGithub(chave="updated_at", descricao="Data/hora da última atualização (UTC)."),
    CampoGithub(chave="html_url", descricao="Link da execução no GitHub."),
    CampoGithub(chave="run_number", descricao="Número sequencial da execução no workflow."),
    CampoGithub(chave="workflow_id", descricao="Identificador do workflow."),
)


def campos_github_runs() -> tuple[str, ...]:
    """Devolve os nomes de campos extraídos de cada execução do GitHub Actions."""
    return tuple(c.chave for c in CAMPOS_GITHUB_RUNS)


# ───────────────────────── Visão geral dos recursos ─────────────────────────

RECURSOS: tuple[RecursoColeta, ...] = (
    RecursoColeta(
        fonte="github",
        nome="Execuções de CI (Actions)",
        destino="coleta/data/github/runs-<repo>.json",
        descricao="Histórico completo de workflow runs desde o início do semestre.",
    ),
    RecursoColeta(
        fonte="github",
        nome="Issues e Pull Requests",
        destino="coleta/data/github/issues-<repo>.json",
        descricao="Metadados de issues e PRs (estado, labels, responsáveis, milestone, tamanho do corpo).",
    ),
    RecursoColeta(
        fonte="github",
        nome="Commits e arquivos alterados",
        destino="coleta/data/github/commits-<repo>.json",
        descricao="Commits desde o início do semestre com lista de arquivos alterados e linhas +/-.",
    ),
    RecursoColeta(
        fonte="sonar",
        nome="Painel do SonarCloud",
        destino="coleta/data/sonar/sonar-<timestamp>.json",
        descricao="Métricas atuais, série histórica, Quality Gate, issues graves e medidas por arquivo.",
    ),
    RecursoColeta(
        fonte="releases",
        nome="Métricas de Releases",
        destino="coleta/data/releases/<repo>/<tag>.json",
        descricao="Métricas brutas do SonarCloud com identificação explícita de release (tipo, tag, commit).",
    ),
    RecursoColeta(
        fonte="zenhub",
        nome="Sprints, velocity e backlog",
        destino="coleta/data/zenhub/velocity/zenhub-velocity-<timestamp>.json",
        descricao="Sprints, issues, mudanças de escopo, releases, backlog e transferências de pipeline.",
    ),
)
