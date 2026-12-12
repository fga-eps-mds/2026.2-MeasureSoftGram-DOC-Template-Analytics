"""Cliente HTTP (httpx) para a Web API do SonarCloud."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from coleta.catalogo import metricas_sonar
from coleta.core.http import criar_cliente_http

MAX_METRICAS_POR_CHAMADA = 15  # limite de metricKeys do api/measures/component_tree


class SonarError(RuntimeError):
    """Erro geral ao consultar a API do SonarCloud."""


class SonarAuthError(SonarError):
    """Falha de autenticação ou permissão no SonarCloud (HTTP 401/403)."""


def _float(valor) -> float | None:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


@dataclass
class SonarClient:
    """Cliente de leitura da Web API do SonarCloud usando httpx."""

    url: str = "https://sonarcloud.io"
    organizacao: str = ""
    token: str | None = field(default=None, repr=False)
    timeout: float = 30.0
    max_tentativas: int = 4
    dormir: Callable[[float], None] = time.sleep
    http: httpx.Client | None = field(default=None, repr=False)
    requisicoes: int = 0

    def __post_init__(self) -> None:
        if self.http is None:
            headers = {"Accept": "application/json"}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            self.http = criar_cliente_http(headers=headers, timeout=self.timeout)

    @classmethod
    def do_ambiente(cls, **kw) -> SonarClient:
        return cls(token=os.environ.get("SONAR_TOKEN") or None, **kw)

    def __repr__(self) -> str:
        return (
            f"SonarClient(url={self.url!r}, organizacao={self.organizacao!r}, "
            f"token={'***' if self.token else None})"
        )

    def fechar(self) -> None:
        if self.http is not None:
            self.http.close()

    def get(self, caminho: str, params: dict) -> dict:
        assert self.http is not None
        ultimo = "sem resposta"
        for tentativa in range(self.max_tentativas):
            self.requisicoes += 1
            try:
                resp = self.http.get(f"{self.url.rstrip('/')}/{caminho.lstrip('/')}", params=params)
            except (httpx.HTTPError, TimeoutError, ConnectionError, OSError) as erro:
                ultimo = str(erro) or erro.__class__.__name__
                self.dormir(2**tentativa)
                continue

            try:
                corpo = resp.json()
            except ValueError:
                corpo = None

            if resp.status_code in (401, 403):
                raise SonarAuthError(
                    f"O SonarCloud recusou o acesso (HTTP {resp.status_code}). Confira o SONAR_TOKEN."
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                ultimo = f"HTTP {resp.status_code}"
                self.dormir(2**tentativa)
                continue
            if resp.status_code >= 400:
                erros = (corpo or {}).get("errors", []) if isinstance(corpo, dict) else []
                msgs = "; ".join(e.get("msg", "") for e in erros if isinstance(e, dict))
                raise SonarError(msgs or f"HTTP {resp.status_code}")
            return corpo if isinstance(corpo, dict) else {}

        raise SonarError(f"SonarCloud indisponível depois de {self.max_tentativas} tentativas ({ultimo}).")

    # ───────────────────────── recursos ─────────────────────────

    def descobrir_projetos(self, busca: str) -> list[str]:
        dados = self.get(
            "api/components/search",
            {"organization": self.organizacao, "qualifiers": "TRK", "q": busca, "ps": 100},
        )
        return sorted(c["key"] for c in dados.get("components", []) if c.get("key"))

    def ultima_analise(self, projeto: str, branch: str | None = None) -> dict:
        """Revisão (commit SHA) e data da última análise do projeto no SonarCloud."""
        params: dict[str, str | int] = {"project": projeto, "ps": 1}
        if branch:
            params["branch"] = branch
        try:
            dados = self.get("api/project_analyses/search", params)
        except SonarError:
            return {}
        analise = ((dados or {}).get("analyses") or [{}])[0] if isinstance(dados, dict) else {}
        return {"revisao": analise.get("revision"), "data": analise.get("date")}

    def medidas(self, projeto: str, branch: str | None, chaves: list[str] | None = None) -> dict:
        chaves_alvo = chaves or metricas_sonar("atual")
        params: dict[str, str] = {"component": projeto, "metricKeys": ",".join(chaves_alvo)}
        if branch:
            params["branch"] = branch
        dados = self.get("api/measures/component", params)
        comp = dados.get("component") or {}
        return {m["metric"]: m.get("value") for m in comp.get("measures", []) if "metric" in m}

    def historico(self, projeto: str, branch: str | None, chaves: list[str] | None = None) -> dict:
        chaves_alvo = chaves or metricas_sonar("historico")
        params: dict[str, str | int] = {"component": projeto, "metrics": ",".join(chaves_alvo), "ps": 1000}
        if branch:
            params["branch"] = branch
        dados = self.get("api/measures/search_history", params)
        return {
            m["metric"]: [
                {"date": h.get("date"), "value": h.get("value")}
                for h in m.get("history", [])
                if h.get("value") is not None
            ]
            for m in dados.get("measures", [])
            if "metric" in m
        }

    def quality_gate(self, projeto: str, branch: str | None) -> dict:
        params: dict[str, str] = {"projectKey": projeto}
        if branch:
            params["branch"] = branch
        dados = self.get("api/qualitygates/project_status", params).get("projectStatus") or {}
        return {
            "status": dados.get("status"),
            "condicoes": [
                {
                    "metrica": c.get("metricKey"),
                    "status": c.get("status"),
                    "valor": c.get("actualValue"),
                    "limite": c.get("errorThreshold"),
                    "comparador": c.get("comparator"),
                }
                for c in dados.get("conditions", [])
            ],
        }

    def issues_abertas(self, projeto: str, branch: str | None) -> dict:
        params: dict[str, str | int] = {
            "componentKeys": projeto,
            "resolved": "false",
            "ps": 1,
            "facets": "severities,types",
        }
        if branch:
            params["branch"] = branch
        dados = self.get("api/issues/search", params)
        facetas = {
            f.get("property"): {v["val"]: v.get("count", 0) for v in f.get("values", [])}
            for f in dados.get("facets", [])
        }
        return {
            "total": dados.get("total", (dados.get("paging") or {}).get("total")),
            "severidades": facetas.get("severities", {}),
            "tipos": facetas.get("types", {}),
        }

    def issues_graves(self, projeto: str, branch: str | None, max_paginas: int = 10) -> list[dict]:
        saida: list[dict] = []
        for pagina in range(1, max_paginas + 1):
            params: dict[str, str | int] = {
                "componentKeys": projeto,
                "resolved": "false",
                "severities": "BLOCKER,CRITICAL",
                "ps": 500,
                "p": pagina,
            }
            if branch:
                params["branch"] = branch
            dados = self.get("api/issues/search", params)
            issues = dados.get("issues") or []
            qualificadores = {c.get("key"): c.get("qualifier") for c in dados.get("components") or []}
            for item in issues:
                comp = item.get("component") or ""
                saida.append(
                    {
                        "regra": item.get("rule"),
                        "severidade": item.get("severity"),
                        "tipo": item.get("type"),
                        "arquivo": comp.split(":", 1)[1] if ":" in comp else comp,
                        "qualifier": qualificadores.get(comp),
                        "linha": item.get("line"),
                        "mensagem": item.get("message"),
                    }
                )
            total = (dados.get("paging") or {}).get("total", dados.get("total", 0))
            if pagina * 500 >= total or not issues:
                break
        return saida

    def arquivos(
        self,
        projeto: str,
        branch: str | None,
        chaves: list[str] | None = None,
        max_paginas: int = 20,
    ) -> dict:
        chaves_alvo = list(chaves or metricas_sonar("arquivo"))
        componentes: dict[str, dict] = {}
        medidas_por_comp: dict[str, dict[str, float | None]] = {}
        for i in range(0, len(chaves_alvo), MAX_METRICAS_POR_CHAMADA):
            lote = chaves_alvo[i : i + MAX_METRICAS_POR_CHAMADA]
            for pagina in range(1, max_paginas + 1):
                params: dict[str, str | int] = {
                    "component": projeto,
                    "qualifiers": "DIR,FIL,UTS",
                    "metricKeys": ",".join(lote),
                    "ps": 500,
                    "p": pagina,
                    "strategy": "all",
                }
                if branch:
                    params["branch"] = branch
                dados = self.get("api/measures/component_tree", params)
                comps = dados.get("components") or []
                for c in comps:
                    chave = c.get("key") or c.get("path") or c.get("name")
                    componentes.setdefault(chave, c)
                    medidas_por_comp.setdefault(chave, {}).update(
                        {
                            m.get("metric"): _float(m.get("value"))
                            for m in c.get("measures", [])
                            if "metric" in m
                        }
                    )
                total = (dados.get("paging") or {}).get("total", 0)
                if pagina * 500 >= total or not comps:
                    break
        linhas = [
            [
                c.get("path") or c.get("name"),
                c.get("qualifier"),
                c.get("language"),
                *[medidas_por_comp[k].get(m) for m in chaves_alvo],
            ]
            for k, c in componentes.items()
        ]
        return {"colunas": ["path", "qualifier", "language"], "metricas": chaves_alvo, "linhas": linhas}

    def arvore_componentes(
        self,
        projeto: str,
        chaves: list[str],
        branch: str | None = None,
        max_paginas: int = 20,
    ) -> dict:
        """Resposta bruta paginada de ``api/measures/component_tree`` (agrupando lotes de até 15 métricas)."""
        base: dict | None = None
        componentes: dict[str, dict] = {}
        total_final = 0
        for i in range(0, len(chaves), MAX_METRICAS_POR_CHAMADA):
            lote = chaves[i : i + MAX_METRICAS_POR_CHAMADA]
            for pagina in range(1, max_paginas + 1):
                params: dict[str, str | int] = {
                    "component": projeto,
                    "metricKeys": ",".join(lote),
                    "ps": 500,
                    "p": pagina,
                }
                if branch:
                    params["branch"] = branch
                dados = self.get("api/measures/component_tree", params)
                bc = dados.get("baseComponent")
                if bc:
                    if base is None:
                        base = {**bc, "measures": list(bc.get("measures") or [])}
                    else:
                        existentes = {m.get("metric") for m in base.get("measures", [])}
                        for m in bc.get("measures") or []:
                            if m.get("metric") not in existentes:
                                base["measures"].append(m)
                                existentes.add(m.get("metric"))
                comps = dados.get("components") or []
                for c in comps:
                    chave = c.get("key") or c.get("path") or c.get("name")
                    if chave not in componentes:
                        componentes[chave] = {**c, "measures": list(c.get("measures") or [])}
                    else:
                        existentes = {m.get("metric") for m in componentes[chave]["measures"]}
                        for m in c.get("measures") or []:
                            if m.get("metric") not in existentes:
                                componentes[chave]["measures"].append(m)
                                existentes.add(m.get("metric"))
                total_final = max(total_final, (dados.get("paging") or {}).get("total", len(componentes)))
                if pagina * 500 >= total_final or not comps:
                    break
        if not base or not componentes:
            raise SonarError("árvore do projeto vazia")
        lista_comps = list(componentes.values())
        return {
            "paging": {"pageIndex": 1, "pageSize": len(lista_comps), "total": total_final},
            "baseComponent": base,
            "components": lista_comps,
        }
