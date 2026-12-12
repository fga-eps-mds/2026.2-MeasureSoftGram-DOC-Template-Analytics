"""Testes da coleta de Releases (no cron diário, sem Assets e com identificação própria)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from coleta.catalogo import metricas_sonar
from coleta.fontes.github.client import GitHubClient
from coleta.fontes.releases import coletor as rc
from coleta.fontes.sonar.client import SonarClient

AGORA = datetime(2027, 2, 15, 20, 0, tzinfo=UTC)


def _clientes(releases_api: list[dict], *, sha_tag: str = "a" * 40, rev_sonar: str = "a" * 40):
    def gh_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/releases"):
            return httpx.Response(200, json=releases_api)
        if "/commits/" in req.url.path:
            return httpx.Response(200, json={"sha": sha_tag})
        return httpx.Response(404)

    def sonar_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/measures/component_tree"):
            return httpx.Response(
                200,
                json={
                    "paging": {"pageIndex": 1, "pageSize": 1, "total": 1},
                    "baseComponent": {
                        "key": req.url.params["component"],
                        "measures": [{"metric": "ncloc", "value": "500"}],
                    },
                    "components": [
                        {
                            "key": f"{req.url.params['component']}:src/app.py",
                            "path": "src/app.py",
                            "measures": [{"metric": "ncloc", "value": "500"}],
                        }
                    ],
                },
            )
        if req.url.path.endswith("/project_analyses/search"):
            return httpx.Response(
                200,
                json={"analyses": [{"revision": rev_sonar, "date": "2027-02-15T17:55:00+0000"}]},
            )
        return httpx.Response(404)

    gh = GitHubClient(organizacao="exemplo-org", http=httpx.Client(transport=httpx.MockTransport(gh_handler)))
    sonar = SonarClient(
        url="https://sonarcloud.io",
        organizacao="exemplo-org",
        dormir=lambda _s: None,
        http=httpx.Client(transport=httpx.MockTransport(sonar_handler)),
    )
    return gh, sonar


def test_primeira_execucao_coleta_release_do_semestre_e_ignora_anteriores(tmp_path: Path, cfg_exemplo):
    releases_api = [
        {
            "tag_name": "v0.9.0",
            "draft": False,
            "published_at": "2026-11-10T10:00:00Z",
            "html_url": "https://github.com/exemplo-org/20XX.X-Projeto-Backend/releases/tag/v0.9.0",
        },
        {
            "tag_name": "v1.0.0",
            "draft": False,
            "published_at": "2027-02-15T18:00:00Z",
            "html_url": "https://github.com/exemplo-org/20XX.X-Projeto-Backend/releases/tag/v1.0.0",
        },
        {
            "tag_name": "v1.1.0-draft",
            "draft": True,
            "published_at": "2027-02-15T19:00:00Z",
        },
        {
            "tag_name": "build-123",
            "draft": False,
            "published_at": "2027-02-15T19:00:00Z",
        },
    ]
    gh, sonar = _clientes(releases_api)
    gravados = rc.executar(
        cfg_exemplo,
        pasta=tmp_path,
        repos="Backend",
        github_client=gh,
        sonar_client=sonar,
        agora=AGORA,
        log=lambda *_: None,
    )

    assert len(gravados) == 1
    assert gravados[0] == tmp_path / "20XX.X-Projeto-Backend" / "v1.0.0.json"

    dados = json.loads(gravados[0].read_text(encoding="utf-8"))
    assert dados["tipo"] == "release"
    assert dados["tag"] == "v1.0.0"
    assert dados["confere"] is True
    assert dados["metricas_solicitadas"] == metricas_sonar("release")
    assert dados["dados"]["baseComponent"]["key"] == "exemplo-org_20XX.X-Projeto-Backend"

    reg = rc.carregar_registro(tmp_path)["repositorios"]["20XX.X-Projeto-Backend"]
    assert reg["v0.9.0"]["situacao"] == "anterior"
    assert reg["v1.0.0"]["situacao"] == "coletado"
    assert "v1.1.0-draft" not in reg
    assert "build-123" not in reg


def test_segunda_execucao_nao_recoleta_release_ja_registrada(tmp_path: Path, cfg_exemplo):
    releases_api = [
        {
            "tag_name": "v1.0.0",
            "draft": False,
            "published_at": "2027-02-15T18:00:00Z",
            "html_url": "https://github.com/exemplo-org/20XX.X-Projeto-Backend/releases/tag/v1.0.0",
        }
    ]
    gh, sonar = _clientes(releases_api)
    assert (
        len(
            rc.executar(
                cfg_exemplo,
                pasta=tmp_path,
                repos="Backend",
                github_client=gh,
                sonar_client=sonar,
                agora=AGORA,
                log=lambda *_: None,
            )
        )
        == 1
    )
    assert (
        len(
            rc.executar(
                cfg_exemplo,
                pasta=tmp_path,
                repos="Backend",
                github_client=gh,
                sonar_client=sonar,
                agora=AGORA,
                log=lambda *_: None,
            )
        )
        == 0
    )


def test_sinaliza_confere_false_quando_sonar_ja_analisou_commit_mais_novo(tmp_path: Path, cfg_exemplo):
    releases_api = [
        {
            "tag_name": "v1.0.0",
            "draft": False,
            "published_at": "2027-02-15T18:00:00Z",
            "html_url": "https://github.com/exemplo-org/20XX.X-Projeto-Backend/releases/tag/v1.0.0",
        }
    ]
    gh, sonar = _clientes(releases_api, sha_tag="a" * 40, rev_sonar="b" * 40)
    gravados = rc.executar(
        cfg_exemplo,
        pasta=tmp_path,
        repos="Backend",
        github_client=gh,
        sonar_client=sonar,
        agora=AGORA,
        log=lambda *_: None,
    )
    dados = json.loads(gravados[0].read_text(encoding="utf-8"))
    assert dados["confere"] is False
    assert dados["commit_tag"] == "a" * 40
    assert dados["revisao_sonar"] == "b" * 40
