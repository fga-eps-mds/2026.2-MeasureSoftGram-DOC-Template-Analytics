"""Coletor do ZenHub: orquestra cliente GraphQL -> normalização -> snapshot JSON."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from coleta import PASTA_DADOS
from coleta.core import alertas
from coleta.core.config_coleta import ConfigColeta, carregar_config
from coleta.core.env import carregar_env
from coleta.core.saneamento import mesmo_payload
from coleta.fontes.zenhub import normalizacao as norm
from coleta.fontes.zenhub.client import ZenhubAuthError, ZenhubClient, ZenhubError

PASTA_ZENHUB = PASTA_DADOS / "zenhub" / "velocity"
MAX_ISSUES_AVULSAS = 400
MAX_HISTORICOS = 400


def _dt(texto: str | None) -> datetime | None:
    if not texto:
        return None
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def ultimo_snapshot(pasta: Path = PASTA_ZENHUB) -> tuple[dict | None, str]:
    arquivos = sorted(Path(pasta).glob("zenhub-velocity-*.json"))
    if not arquivos:
        return None, ""
    return json.loads(arquivos[-1].read_text(encoding="utf-8")), arquivos[-1].name


def salvar_snapshot(snapshot: dict, pasta: Path = PASTA_ZENHUB) -> Path:
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    anterior, nome_antigo = ultimo_snapshot(pasta)
    if anterior and nome_antigo and mesmo_payload(snapshot, anterior):
        return pasta / nome_antigo
    dt = _dt(snapshot["coletado_em"]) or datetime.now(UTC)
    quando = dt.strftime("%Y-%m-%dT%H%M")
    destino = pasta / f"zenhub-velocity-{quando}.json"
    destino.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
    return destino


def coletar_backlog(cliente: ZenhubClient, avisos: list[str], log=print) -> dict | None:
    if not hasattr(cliente, "get_pipelines"):
        return None
    try:
        pipelines = [{"pipeline_id": p.get("id"), "pipeline": p.get("name")} for p in cliente.get_pipelines()]
    except ZenhubAuthError:
        raise
    except ZenhubError as erro:
        avisos.append(f"Backlog não coletado: a lista de pipelines falhou ({erro}).")
        log(f"Backlog: falhou ao ler os pipelines: {erro}")
        return None
    log(f"Backlog: {len(pipelines)} pipelines")
    issues, falhas = [], []
    for ordem, p in enumerate(pipelines):
        p["ordem"] = ordem
        try:
            nos, total = cliente.get_pipeline_issues(p["pipeline_id"])
        except ZenhubAuthError:
            raise
        except ZenhubError as erro:
            falhas.append(p["pipeline"])
            avisos.append(f"Backlog: pipeline {p['pipeline']} não coletado ({erro}).")
            continue
        p["total"] = total if total is not None else len(nos)
        for no in nos:
            issues.append({**norm.issue_backlog(no, p["pipeline"]), "pipeline_ordem": ordem})
        log(f"  {p['pipeline']}: {len(nos)} issues")
    if falhas and len(falhas) == len(pipelines):
        return None
    return {"pipelines": pipelines, "issues": issues, "pipelines_com_falha": falhas}


def coletar_transferencias(
    cliente: ZenhubClient,
    issues: dict,
    backlog: dict | None,
    anterior: dict | None,
    avisos: list[str],
    *,
    prefixo_repos: str = "",
    log=print,
) -> dict | None:
    if not hasattr(cliente, "get_issue_timeline"):
        return None
    universo = dict(issues)
    for b in (backlog or {}).get("issues") or []:
        universo.setdefault(b["issue_id"], b)
    alvo = [
        i
        for i in universo.values()
        if not i.get("is_pull_request")
        and (not prefixo_repos or str(i.get("repository") or "").startswith(prefixo_repos))
    ]
    antigas = (anterior or {}).get("transferencias_pipeline") or {}
    estado_antigo = {
        **(anterior or {}).get("issues", {}),
        **{b["issue_id"]: b for b in ((anterior or {}).get("backlog") or {}).get("issues") or []},
    }
    saida: dict[str, list[dict]] = {}
    buscar = []
    for i in alvo:
        velho = estado_antigo.get(i["issue_id"]) or {}
        if (
            i["issue_id"] in antigas
            and i.get("state") == "CLOSED"
            and velho.get("state") == "CLOSED"
            and velho.get("closed_at") == i.get("closed_at")
        ):
            saida[i["issue_id"]] = antigas[i["issue_id"]]
        else:
            buscar.append(i)
    if len(buscar) > MAX_HISTORICOS:
        avisos.append(
            f"{len(buscar)} issues precisam do histórico de pipelines; "
            f"buscadas as {MAX_HISTORICOS} primeiras."
        )
        buscar = buscar[:MAX_HISTORICOS]
    log(f"Histórico de pipelines: {len(saida)} reaproveitadas, {len(buscar)} a buscar")
    falhas = []
    for i in buscar:
        try:
            nos = cliente.get_issue_timeline(i["issue_id"])
        except ZenhubAuthError:
            raise
        except ZenhubError as erro:
            falhas.append(f"{i.get('repository')}#{i.get('number')} ({erro})")
            continue
        eventos = [t for t in (norm.transferencia(n, cliente.workspace_id) for n in nos) if t and t["em"]]
        saida[i["issue_id"]] = sorted(eventos, key=lambda t: t["em"])
    if falhas:
        avisos.append(
            f"Histórico de pipelines não coletado para {len(falhas)} issue(s): "
            + "; ".join(falhas[:5])
            + ("..." if len(falhas) > 5 else "")
            + "."
        )
    if buscar and len(falhas) == len(buscar) and not saida:
        return None
    return saida


def coletar(
    cliente: ZenhubClient,
    *,
    agora: datetime | None = None,
    anterior: dict | None = None,
    prefixo_repos: str = "",
    log=print,
) -> dict:
    agora = agora or datetime.now(UTC)
    avisos: list[str] = []
    if hasattr(cliente, "log"):
        cliente.log = log

    sprints = [norm.sprint(s) for s in cliente.get_sprints()]
    sprints.sort(key=lambda s: s["start_at"] or "")
    log(f"{len(sprints)} sprints no workspace")

    issues: dict[str, dict] = {}
    for s in sprints:
        s["issue_ids"], s["scope_changes"], s["scope_total"] = [], [], 0
        inicio = _dt(s["start_at"])
        if inicio is None or inicio > agora:
            s["coletada"] = False
            continue
        s["coletada"] = True
        s["falhas"] = []
        try:
            for no in cliente.get_sprint_issues(s["sprint_id"]):
                i = norm.issue(no)
                issues[i["issue_id"]] = i
                if i["issue_id"] not in s["issue_ids"]:
                    s["issue_ids"].append(i["issue_id"])
        except ZenhubAuthError:
            raise
        except ZenhubError as erro:
            s["falhas"].append("issues")
            avisos.append(f"{s['sprint_name']}: issues não coletadas ({erro}).")
        try:
            eventos, total = cliente.get_sprint_scope_changes(s["sprint_id"])
            s["scope_changes"] = sorted(
                (norm.scope_change(e) for e in eventos), key=lambda e: e["effective_at"] or ""
            )
            s["scope_total"] = total if total is not None else len(eventos)
            if total is not None and total != len(eventos):
                avisos.append(
                    f"{s['sprint_name']}: o ZenHub informou {total} eventos de escopo "
                    f"e vieram {len(eventos)}."
                )
        except ZenhubAuthError:
            raise
        except ZenhubError as erro:
            s["falhas"].append("scope")
            avisos.append(f"{s['sprint_name']}: histórico de escopo não coletado ({erro}).")

    faltam = sorted(
        {
            e["issue_id"]
            for s in sprints
            for e in s["scope_changes"]
            if e["issue_id"] and e["issue_id"] not in issues
        }
    )
    if len(faltam) > MAX_ISSUES_AVULSAS:
        avisos.append(f"{len(faltam)} issues fora das sprints; detalhadas as {MAX_ISSUES_AVULSAS} primeiras.")
    for issue_id in faltam[:MAX_ISSUES_AVULSAS]:
        try:
            no = cliente.get_issue(issue_id)
        except ZenhubError as erro:
            avisos.append(f"Issue {issue_id} não detalhada: {erro}")
            continue
        if no:
            issues[issue_id] = norm.issue(no)

    releases = []
    for r in cliente.get_releases():
        rel = norm.release(r)
        rel["issue_ids"] = cliente.get_release_issue_ids(rel["release_id"])
        releases.append(rel)

    backlog = coletar_backlog(cliente, avisos, log)
    transferencias = coletar_transferencias(
        cliente, issues, backlog, anterior, avisos, prefixo_repos=prefixo_repos, log=log
    )

    return {
        "versao": 2,
        "fonte": "ZenHub GraphQL API (https://api.zenhub.com/public/graphql)",
        "workspace_id": cliente.workspace_id,
        "coletado_em": agora.astimezone(UTC).isoformat(timespec="seconds"),
        "requisicoes": cliente.requisicoes,
        "sprints": sprints,
        "issues": issues,
        "releases": releases,
        "backlog": backlog,
        "transferencias_pipeline": transferencias,
        "avisos": avisos,
    }


def executar(
    cfg: ConfigColeta | None = None,
    *,
    pasta: Path = PASTA_ZENHUB,
    cliente: ZenhubClient | None = None,
    agora: datetime | None = None,
    log=print,
) -> Path:
    cfg = cfg or carregar_config()
    if cliente is None:
        carregar_env()
        cliente = ZenhubClient.do_ambiente(workspace_id=cfg.fontes.zenhub.workspace)
    anterior, _ = ultimo_snapshot(pasta)
    snap = coletar(cliente, agora=agora, anterior=anterior, prefixo_repos=cfg.prefixo_repositorios, log=log)
    destino = salvar_snapshot(snap, pasta=pasta)
    for aviso_msg in snap.get("avisos", []):
        alertas.aviso("ZenHub", aviso_msg)
    log(f"ZenHub salvo em {destino.name} ({cliente.requisicoes} requisições)")
    return destino
