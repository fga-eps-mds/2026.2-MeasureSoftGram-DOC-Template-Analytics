"""Cliente HTTP (httpx) para a API REST do GitHub."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import httpx

from coleta.core.http import criar_cliente_http

API_URL = "https://api.github.com"


@dataclass
class GitHubClient:
    """Cliente de leitura para a API REST do GitHub (runs, issues, commits e releases)."""

    organizacao: str
    token: str | None = field(default=None, repr=False)
    base_url: str = API_URL
    timeout: float = 30.0
    http: httpx.Client | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.http is None:
            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            self.http = criar_cliente_http(headers=headers, timeout=self.timeout)

    @classmethod
    def do_ambiente(cls, organizacao: str, **kw) -> GitHubClient:
        return cls(organizacao=organizacao, token=os.environ.get("GITHUB_TOKEN") or None, **kw)

    def __repr__(self) -> str:
        return f"GitHubClient(organizacao={self.organizacao!r}, token={'***' if self.token else None})"

    def fechar(self) -> None:
        if self.http is not None:
            self.http.close()

    def get(self, caminho: str, params: dict | None = None) -> httpx.Response:
        assert self.http is not None
        url = caminho if caminho.startswith("http") else f"{self.base_url}/{caminho.lstrip('/')}"
        return self.http.get(url, params=params, timeout=self.timeout)

    def paginar(self, caminho: str, params: dict | None = None, max_paginas: int = 30) -> list[dict]:
        itens: list[dict] = []
        base_params = dict(params or {})
        for pagina in range(1, max_paginas + 1):
            resp = self.get(caminho, params={**base_params, "per_page": 100, "page": pagina})
            if resp.status_code in (404, 409):
                return itens
            resp.raise_for_status()
            lote = resp.json() or []
            itens.extend(lote)
            if len(lote) < 100:
                break
        return itens

    def listar_releases(self, repo: str) -> list[dict]:
        resp = self.get(f"repos/{self.organizacao}/{repo}/releases", params={"per_page": 100})
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        return resp.json() or []

    def commit_da_tag(self, repo: str, tag: str) -> str | None:
        """SHA do commit da tag (``commits/<tag>`` resolve tags anotadas)."""
        try:
            resp = self.get(f"repos/{self.organizacao}/{repo}/commits/{tag}")
            if resp.status_code != 200:
                return None
            dados = resp.json()
        except Exception:  # noqa: BLE001
            return None
        return dados.get("sha") if isinstance(dados, dict) else None
