"""Coletor do GitHub: execuções de CI (Actions), issues/PRs e commits com arquivos alterados."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from coleta import PASTA_DADOS
from coleta.catalogo import campos_github_runs
from coleta.core import alertas
from coleta.core.config_coleta import ConfigColeta, carregar_config
from coleta.core.env import carregar_env
from coleta.core.repositorios import normalizar_repositorios
from coleta.core.saneamento import mesmo_payload
from coleta.fontes.github.client import GitHubClient

PASTA_GITHUB = PASTA_DADOS / "github"
LIMITE_BUSCA = 1000
JANELA = timedelta(days=7)
JANELA_MINIMA = timedelta(hours=1)


class _RepoSemActions(Exception):
    pass


def _iso(momento: datetime) -> str:
    return momento.strftime("%Y-%m-%dT%H:%M:%SZ")


def janelas(ini: datetime, fim: datetime, passo: timedelta = JANELA) -> list[tuple[datetime, datetime]]:
    saida: list[tuple[datetime, datetime]] = []
    while ini < fim:
        saida.append((ini, min(ini + passo, fim)))
        ini += passo
    return saida


def _runs_da_janela(
    cliente: GitHubClient,
    repo: str,
    ini: datetime,
    fim: datetime,
    pode_dividir: bool = True,
) -> tuple[int, list[dict]]:
    campos = campos_github_runs()
    caminho = f"repos/{cliente.organizacao}/{repo}/actions/runs"
    filtro = f"{_iso(ini)}..{_iso(fim - timedelta(seconds=1))}"
    runs: list[dict] = []
    total = 0
    for pagina in range(1, LIMITE_BUSCA // 100 + 1):
        resp = cliente.get(caminho, params={"per_page": 100, "page": pagina, "created": filtro})
        if resp.status_code == 404:
            raise _RepoSemActions
        resp.raise_for_status()
        dados = resp.json()
        total = max(total, int(dados.get("total_count") or 0))
        if total > LIMITE_BUSCA and pode_dividir:
            return total, []
        lote = dados.get("workflow_runs") or []
        runs.extend({k: item.get(k) for k in campos} for item in lote)
        if len(lote) < 100:
            break
    return total, runs


def coletar_runs(
    cliente: GitHubClient,
    repo: str,
    desde: str,
    agora: datetime | None = None,
    log=print,
) -> dict:
    ini = datetime.fromisoformat(desde).replace(tzinfo=UTC)
    fim = (agora or datetime.now(UTC)) + timedelta(minutes=1)
    pendentes = janelas(ini, fim)
    runs: list[dict] = []
    total = 0
    avisos: list[str] = []
    try:
        while pendentes:
            a, b = pendentes.pop(0)
            divisivel = b - a > JANELA_MINIMA
            n, lote = _runs_da_janela(cliente, repo, a, b, pode_dividir=divisivel)
            if n > LIMITE_BUSCA and divisivel:
                meio = a + (b - a) / 2
                pendentes[:0] = [(a, meio), (meio, b)]
                continue
            if n > LIMITE_BUSCA:
                avisos.append(f"{_iso(a)}..{_iso(b)}: {n} execuções, só {len(lote)} lidas (teto da API)")
            total += n
            runs.extend(lote)
    except _RepoSemActions:
        return {"erro": "repositório não encontrado ou sem Actions"}

    vistos: set = set()
    unicos: list[dict] = []
    for item in runs:
        if item["id"] not in vistos:
            vistos.add(item["id"])
            unicos.append(item)
    unicos.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    for aviso_msg in avisos:
        log(f"{repo}: aviso — {aviso_msg}")
        alertas.aviso(f"GitHub {repo}", f"execuções de CI: {aviso_msg}")
    return {"total_count": total, "workflow_runs": unicos, **({"avisos": avisos} if avisos else {})}


def coletar_issues(cliente: GitHubClient, repo: str) -> list[dict]:
    saida: list[dict] = []
    for x in cliente.paginar(f"repos/{cliente.organizacao}/{repo}/issues", {"state": "all"}):
        corpo = (x.get("body") or "").strip()
        saida.append(
            {
                "number": x.get("number"),
                "title": x.get("title"),
                "state": x.get("state"),
                "is_pull_request": "pull_request" in x,
                "created_at": x.get("created_at"),
                "closed_at": x.get("closed_at"),
                "updated_at": x.get("updated_at"),
                "labels": [lb.get("name") for lb in x.get("labels") or [] if isinstance(lb, dict)],
                "type": (x.get("type") or {}).get("name") if isinstance(x.get("type"), dict) else None,
                "assignees": [a.get("login") for a in x.get("assignees") or [] if isinstance(a, dict)],
                "milestone": (x.get("milestone") or {}).get("title") if x.get("milestone") else None,
                "milestone_due_on": (x.get("milestone") or {}).get("due_on") if x.get("milestone") else None,
                "body_chars": len(corpo),
                "html_url": x.get("html_url"),
                "author": (x.get("user") or {}).get("login"),
            }
        )
    return saida


def coletar_commits(
    cliente: GitHubClient,
    repo: str,
    desde: str,
    branch: str | None = None,
    anteriores: dict[str, dict] | None = None,
    max_detalhes: int = 300,
) -> dict:
    base = f"repos/{cliente.organizacao}/{repo}"
    branch_usada = branch
    params = {"since": f"{desde}T00:00:00Z"}
    if branch_usada:
        lista = cliente.paginar(f"{base}/commits", {**params, "sha": branch_usada})
    else:
        lista = []
    if not lista:
        branch_usada = None
        lista = cliente.paginar(f"{base}/commits", params)

    anteriores = anteriores or {}
    commits: list[dict] = []
    novos = 0
    for c in lista:
        sha = c.get("sha")
        if sha in anteriores:
            commits.append(anteriores[sha])
            continue
        if novos >= max_detalhes:
            break
        resp = cliente.get(f"{base}/commits/{sha}")
        resp.raise_for_status()
        d = resp.json()
        novos += 1
        info = d.get("commit") or {}
        commits.append(
            {
                "sha": sha,
                "date": (info.get("author") or {}).get("date"),
                "author": (d.get("author") or {}).get("login") or (info.get("author") or {}).get("name"),
                "message": (info.get("message") or "").splitlines()[0][:200] if info.get("message") else "",
                "parents": len(d.get("parents") or []),
                "files": [
                    {
                        "filename": f.get("filename"),
                        "status": f.get("status"),
                        "additions": f.get("additions"),
                        "deletions": f.get("deletions"),
                    }
                    for f in d.get("files") or []
                ],
            }
        )
    return {"branch": branch_usada or "(padrão)", "commits": commits, "detalhes_novos": novos}


def _gravar(destino: Path, cabecalho: dict, dados: dict) -> bool:
    novo = {**cabecalho, **dados}
    if destino.exists():
        try:
            antigo = json.loads(destino.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            antigo = None
        if mesmo_payload(novo, antigo):
            return False
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(novo, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def executar(
    cfg: ConfigColeta | None = None,
    *,
    pasta: Path = PASTA_GITHUB,
    repos: list[str] | str | None = None,
    cliente: GitHubClient | None = None,
    agora: datetime | None = None,
    log=print,
) -> list[Path]:
    cfg = cfg or carregar_config()
    if cliente is None:
        carregar_env()
        cliente = GitHubClient.do_ambiente(cfg.organizacao)

    pasta.mkdir(parents=True, exist_ok=True)
    desde = cfg.inicio_semestre_iso
    agora_dt = agora or datetime.now(UTC)
    agora_iso = agora_dt.isoformat(timespec="seconds")
    gravados: list[Path] = []
    falhas = 0

    repos_alvo = normalizar_repositorios(repos, cfg)
    log(f"Repositórios GitHub a coletar ({len(repos_alvo)}): {', '.join(repos_alvo)}")

    for repo in repos_alvo:
        try:
            dados = coletar_runs(cliente, repo, desde, agora=agora_dt, log=log)
        except Exception as erro:  # noqa: BLE001
            log(f"{repo}: falhou ({erro.__class__.__name__})")
            alertas.falha(f"GitHub {repo}", f"execuções de CI não coletadas ({erro.__class__.__name__})")
            falhas += 1
            continue
        if "erro" in dados:
            log(f"{repo}: {dados['erro']}")
            alertas.falha(f"GitHub {repo}", dados["erro"])
            continue

        cab = {
            "coletado_em": agora_iso,
            "organizacao": cfg.organizacao,
            "repositorio": repo,
            "desde": desde,
        }
        destino = pasta / f"runs-{repo}.json"
        _gravar(destino, {"fonte": "API do GitHub (actions/runs)", **cab}, dados)
        log(f"{repo}: {len(dados['workflow_runs'])} execuções (total_count {dados['total_count']})")
        gravados.append(destino)

        try:
            issues = coletar_issues(cliente, repo)
            destino_issues = pasta / f"issues-{repo}.json"
            _gravar(destino_issues, {"fonte": "API do GitHub (issues)", **cab}, {"issues": issues})
            gravados.append(destino_issues)
            log(f"{repo}: {len(issues)} issues e PRs")
        except Exception as erro:  # noqa: BLE001
            log(f"{repo}: issues falharam ({erro.__class__.__name__})")
            alertas.falha(f"GitHub {repo}", f"issues não coletadas ({erro.__class__.__name__})")

        try:
            destino_commits = pasta / f"commits-{repo}.json"
            antes: dict[str, dict] = {}
            if destino_commits.exists():
                try:
                    antes = {
                        c["sha"]: c
                        for c in json.loads(destino_commits.read_text(encoding="utf-8")).get("commits", [])
                    }
                except (json.JSONDecodeError, OSError, KeyError, TypeError):
                    antes = {}
            com = coletar_commits(cliente, repo, desde, branch=cfg.sonar.branch, anteriores=antes)
            _gravar(destino_commits, {"fonte": "API do GitHub (commits)", **cab}, com)
            gravados.append(destino_commits)
            log(
                f"{repo}: {len(com['commits'])} commits na branch {com['branch']} "
                f"({com['detalhes_novos']} novos)"
            )
        except Exception as erro:  # noqa: BLE001
            log(f"{repo}: commits falharam ({erro.__class__.__name__})")
            alertas.falha(f"GitHub {repo}", f"commits não coletados ({erro.__class__.__name__})")

    if falhas and not gravados:
        raise SystemExit("Nenhum repositório coletado.")
    return gravados
