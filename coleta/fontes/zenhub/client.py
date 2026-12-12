"""Cliente HTTP (httpx) para a API GraphQL pública do ZenHub (100% Python).

Trata autenticação (401/403), rate limit (429 / GraphQL), redução dinâmica de página por
complexidade (>200 pontos), backoff exponencial em 5xx/rede e paginação Relay sem duplicatas.
"""

from __future__ import annotations

import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from coleta.core.http import criar_cliente_http
from coleta.fontes.zenhub import queries

API_URL = "https://api.zenhub.com/public/graphql"

PAGINA = {
    "sprints": 15,
    "issues": 8,
    "scope": 18,
    "releases": 20,
    "release_issues": 100,
    "pipelines": 30,
    "pipeline_issues": 7,
    "timeline": 30,
}


class ZenhubError(RuntimeError):
    """Falha ao consultar o ZenHub."""


class ZenhubAuthError(ZenhubError):
    """Chave ausente, inválida ou sem acesso ao workspace."""


class ZenhubRateLimitError(ZenhubError):
    """Limite de uso esgotado mesmo após novas tentativas."""


class ZenhubUnavailableError(ZenhubError):
    """Timeout, erro de rede ou 5xx persistente."""


class _Complexidade(ZenhubError):
    """Query acima do limite de complexidade (tratada dentro da paginação)."""


def chave_do_ambiente() -> str | None:
    return os.environ.get("ZENHUB_API_KEY") or os.environ.get("ZENHUB_TOKEN") or None


def workspace_do_ambiente() -> str:
    return os.environ.get("ZENHUB_WORKSPACE_ID") or os.environ.get("ZENHUB_WORKSPACE") or ""


@dataclass
class ZenhubClient:
    api_key: str = field(repr=False)
    workspace_id: str = ""
    url: str = API_URL
    timeout: float = 60.0
    max_tentativas: int = 5
    espera_base: float = 2.0
    dormir: Callable[[float], None] = time.sleep
    http: httpx.Client | None = field(default=None, repr=False)
    requisicoes: int = 0
    log: Callable[[str], None] = field(default=lambda _msg: None)

    def __post_init__(self) -> None:
        if not self.api_key:
            raise ZenhubAuthError("ZENHUB_API_KEY não definida. Configure no .env ou nos Secrets do GitHub.")
        if self.http is None:
            self.http = criar_cliente_http(
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=self.timeout,
            )

    @classmethod
    def do_ambiente(cls, workspace_id: str = "", **kw) -> ZenhubClient:
        return cls(
            api_key=chave_do_ambiente() or "",
            workspace_id=workspace_id or workspace_do_ambiente(),
            **kw,
        )

    def __repr__(self) -> str:
        return f"ZenhubClient(workspace_id={self.workspace_id!r}, api_key='***')"

    def fechar(self) -> None:
        if self.http is not None:
            self.http.close()

    def _espera(self, tentativa: int, retry_after=None) -> float:
        if retry_after:
            try:
                return max(float(retry_after), 0.5)
            except (TypeError, ValueError):
                pass
        return self.espera_base * (2**tentativa) + random.uniform(0, 0.5)

    def executar(self, query: str, variaveis: dict) -> dict:
        assert self.http is not None
        ultimo = "sem resposta"
        for tentativa in range(self.max_tentativas):
            self.requisicoes += 1
            try:
                resp = self.http.post(
                    self.url,
                    json={"query": query, "variables": variaveis},
                    headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                )
            except (httpx.HTTPError, TimeoutError, ConnectionError, OSError) as erro:
                ultimo = str(erro) or erro.__class__.__name__
                espera = self._espera(tentativa)
                self.log(
                    f"    rede: {ultimo} — nova tentativa em {espera:.0f} s "
                    f"({tentativa + 1}/{self.max_tentativas})"
                )
                self.dormir(espera)
                continue

            try:
                corpo: Any = resp.json()
            except ValueError:
                corpo = resp.text

            headers = {k.lower(): v for k, v in resp.headers.items()}

            if resp.status_code in (401, 403):
                raise ZenhubAuthError(
                    f"O ZenHub recusou a chave (HTTP {resp.status_code}). Atualize ZENHUB_API_KEY."
                )
            if resp.status_code == 429:
                ultimo = "HTTP 429 (rate limit)"
                espera = self._espera(tentativa, headers.get("retry-after"))
                self.log(f"    rate limit do ZenHub — aguardando {espera:.0f} s")
                self.dormir(espera)
                continue
            if resp.status_code >= 500:
                ultimo = f"HTTP {resp.status_code}"
                espera = self._espera(tentativa)
                self.log(f"    ZenHub respondeu {ultimo} — nova tentativa em {espera:.0f} s")
                self.dormir(espera)
                continue
            if not isinstance(corpo, dict):
                raise ZenhubError(f"Resposta inesperada do ZenHub (HTTP {resp.status_code}).")

            erros = corpo.get("errors") or []
            if erros:
                texto = "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in erros)
                baixo = texto.lower()
                if "complexity" in baixo or "complexidade" in baixo:
                    raise _Complexidade(texto)
                if "rate limit" in baixo or "throttl" in baixo or "too many" in baixo:
                    ultimo = "rate limit (GraphQL)"
                    self.dormir(self._espera(tentativa, headers.get("retry-after")))
                    continue
                if "unauthor" in baixo or "access denied" in baixo:
                    raise ZenhubAuthError(f"O ZenHub recusou o acesso: {texto}")
                if corpo.get("data") is None:
                    raise ZenhubError(f"Erro GraphQL: {texto}")
            if resp.status_code >= 400:
                raise ZenhubError(f"HTTP {resp.status_code} do ZenHub.")
            return corpo.get("data") or {}

        if "rate limit" in ultimo or "429" in ultimo:
            raise ZenhubRateLimitError(f"Limite de uso do ZenHub esgotado ({ultimo}).")
        raise ZenhubUnavailableError(
            f"ZenHub indisponível depois de {self.max_tentativas} tentativas ({ultimo})."
        )

    def paginar(
        self, query: str, variaveis: dict, caminho: list[str], pagina: int
    ) -> tuple[list[dict], dict]:
        nos: list[dict] = []
        vistos: set = set()
        depois = None
        extras: dict = {}
        tamanho = pagina
        while True:
            try:
                data = self.executar(query, {**variaveis, "first": tamanho, "after": depois})
            except _Complexidade:
                if tamanho <= 1:
                    raise ZenhubError(
                        "Query acima do limite de complexidade do ZenHub mesmo com 1 item por página."
                    ) from None
                tamanho = max(1, tamanho // 2)
                self.log(f"    query acima do limite de complexidade — página reduzida para {tamanho}")
                continue
            conexao = data
            for chave in caminho:
                conexao = (conexao or {}).get(chave)
            if conexao is None:
                break
            for k, v in conexao.items():
                if k not in ("nodes", "pageInfo", "edges"):
                    extras[k] = v
            for no in conexao.get("nodes") or []:
                if not isinstance(no, dict):
                    continue
                chave_no = no.get("id") or repr(sorted(no.items(), key=str))
                if chave_no in vistos:
                    continue
                vistos.add(chave_no)
                nos.append(no)
            info = conexao.get("pageInfo") or {}
            if not info.get("hasNextPage") or not info.get("endCursor") or info.get("endCursor") == depois:
                break
            depois = info["endCursor"]
        return nos, extras

    def get_sprints(self) -> list[dict]:
        nos, _ = self.paginar(
            queries.SPRINTS, {"workspaceId": self.workspace_id}, ["workspace", "sprints"], PAGINA["sprints"]
        )
        return nos

    def get_sprint_issues(self, sprint_id: str) -> list[dict]:
        nos, _ = self.paginar(
            queries.SPRINT_ISSUES,
            {"sprintId": sprint_id, "workspaceId": self.workspace_id},
            ["node", "issues"],
            PAGINA["issues"],
        )
        return nos

    def get_sprint_scope_changes(self, sprint_id: str) -> tuple[list[dict], int | None]:
        nos, extras = self.paginar(
            queries.SPRINT_SCOPE_CHANGES, {"sprintId": sprint_id}, ["node", "scopeChange"], PAGINA["scope"]
        )
        return nos, extras.get("totalCount")

    def get_issue(self, issue_id: str) -> dict | None:
        data = self.executar(queries.ISSUE, {"issueId": issue_id, "workspaceId": self.workspace_id})
        no = data.get("node")
        return no if isinstance(no, dict) and no.get("id") else None

    def get_issue_timeline(self, issue_id: str) -> list[dict]:
        nos, _ = self.paginar(
            queries.ISSUE_TIMELINE, {"issueId": issue_id}, ["node", "timelineItems"], PAGINA["timeline"]
        )
        return nos

    def get_releases(self) -> list[dict]:
        nos, _ = self.paginar(
            queries.RELEASES,
            {"workspaceId": self.workspace_id},
            ["workspace", "releases"],
            PAGINA["releases"],
        )
        return nos

    def get_release_issue_ids(self, release_id: str) -> list[str]:
        nos, _ = self.paginar(
            queries.RELEASE_ISSUES,
            {"releaseId": release_id},
            ["node", "issues"],
            PAGINA["release_issues"],
        )
        return [n["id"] for n in nos if n.get("id")]

    def get_pipelines(self) -> list[dict]:
        nos, _ = self.paginar(
            queries.PIPELINES,
            {"workspaceId": self.workspace_id},
            ["workspace", "pipelinesConnection"],
            PAGINA["pipelines"],
        )
        return nos

    def get_pipeline_issues(self, pipeline_id: str) -> tuple[list[dict], int | None]:
        nos, extras = self.paginar(
            queries.PIPELINE_ISSUES,
            {"pipelineId": pipeline_id, "workspaceId": self.workspace_id},
            ["searchIssuesByPipeline"],
            PAGINA["pipeline_issues"],
        )
        return nos, extras.get("totalCount")
