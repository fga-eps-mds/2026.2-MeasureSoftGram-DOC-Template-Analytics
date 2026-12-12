"""Testes da fonte GitHub usando httpx.MockTransport."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from coleta.fontes.github import coletor as gh
from coleta.fontes.github.client import GitHubClient

AGORA = datetime(2027, 1, 15, tzinfo=UTC)


def _cliente_mock(handler) -> GitHubClient:
    return GitHubClient(
        organizacao="exemplo-org",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_janelas_cobre_todo_o_intervalo():
    js = gh.janelas(datetime(2027, 1, 1, tzinfo=UTC), datetime(2027, 1, 18, tzinfo=UTC))
    assert js[0][0] == datetime(2027, 1, 1, tzinfo=UTC)
    assert js[-1][1] == datetime(2027, 1, 18, tzinfo=UTC)
    assert len(js) == 3


def test_coletar_runs_divide_janela_acima_de_1000_execucoes():
    ini = datetime(2027, 1, 5, tzinfo=UTC)
    criadas = [ini + timedelta(minutes=i * 5) for i in range(1200)]

    def handler(req: httpx.Request) -> httpx.Response:
        a, b = req.url.params["created"].split("..")
        dt_a = datetime.fromisoformat(a.replace("Z", "+00:00"))
        dt_b = datetime.fromisoformat(b.replace("Z", "+00:00"))
        pagina = int(req.url.params.get("page", "1"))
        lote = [
            {"id": idx + 1, "created_at": dt.strftime("%Y-%m-%dT%H:%M:%SZ"), "name": "CI"}
            for idx, dt in enumerate(criadas)
            if dt_a <= dt <= dt_b
        ]
        fatiado = lote[(pagina - 1) * 100 : pagina * 100]
        return httpx.Response(200, json={"total_count": len(lote), "workflow_runs": fatiado})

    res = gh.coletar_runs(
        _cliente_mock(handler), "20XX.X-Projeto-Backend", "2027-01-01", agora=AGORA, log=lambda *_: None
    )
    assert res["total_count"] == 1200
    assert len(res["workflow_runs"]) == 1200
    assert "avisos" not in res


def test_coletar_runs_trata_404_como_repo_sem_actions():
    res = gh.coletar_runs(
        _cliente_mock(lambda _req: httpx.Response(404)),
        "20XX.X-Projeto-Backend",
        "2027-01-01",
        agora=AGORA,
        log=lambda *_: None,
    )
    assert "erro" in res


def test_executar_grava_runs_issues_commits_e_evita_sobrescrita_identica(tmp_path: Path, cfg_exemplo):
    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path.endswith("/actions/runs"):
            return httpx.Response(
                200,
                json={
                    "total_count": 1,
                    "workflow_runs": [{"id": 10, "name": "CI", "created_at": "2027-01-05T10:00:00Z"}],
                },
            )
        if path.endswith("/issues"):
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 1,
                        "title": "Setup",
                        "state": "open",
                        "body": "Detalhes",
                        "labels": [{"name": "bug"}],
                    }
                ],
            )
        if path.endswith("/commits"):
            return httpx.Response(200, json=[{"sha": "a" * 40}])
        if path.endswith(f"/commits/{'a' * 40}"):
            return httpx.Response(
                200,
                json={
                    "sha": "a" * 40,
                    "commit": {
                        "author": {"date": "2027-01-05T09:00:00Z", "name": "Dev"},
                        "message": "feat: init",
                    },
                    "parents": [],
                    "files": [{"filename": "app.py", "status": "added", "additions": 10, "deletions": 0}],
                },
            )
        return httpx.Response(404)

    cliente = _cliente_mock(handler)
    gravados = gh.executar(
        cfg_exemplo,
        pasta=tmp_path,
        repos="Backend",
        cliente=cliente,
        agora=AGORA,
        log=lambda *_: None,
    )
    assert len(gravados) == 3
    runs_arq = tmp_path / "runs-20XX.X-Projeto-Backend.json"
    antes = json.loads(runs_arq.read_text(encoding="utf-8"))["coletado_em"]

    gh.executar(
        cfg_exemplo,
        pasta=tmp_path,
        repos="Backend",
        cliente=cliente,
        agora=AGORA + timedelta(days=1),
        log=lambda *_: None,
    )
    depois = json.loads(runs_arq.read_text(encoding="utf-8"))["coletado_em"]
    assert depois == antes
