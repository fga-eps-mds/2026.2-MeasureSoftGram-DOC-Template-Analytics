"""Coletor do SonarCloud: gera snapshots consolidados e gerencia análises pendentes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from coleta import PASTA_DADOS
from coleta.core import alertas
from coleta.core.config_coleta import ConfigColeta, carregar_config
from coleta.core.env import carregar_env
from coleta.core.repositorios import normalizar_repositorios
from coleta.core.saneamento import mesmo_payload
from coleta.fontes.sonar.client import SonarAuthError, SonarClient, SonarError

PASTA_SONAR = PASTA_DADOS / "sonar"


class ColetaIncompleta(SonarError):
    """Algum projeto solicitado falhou; o snapshot parcial foi gravado com o erro registrado."""

    def __init__(self, destino: Path, repos: list[str]):
        super().__init__(f"projetos com erro: {', '.join(repos)} (snapshot em {destino.name})")
        self.destino = destino
        self.repos = repos


def _linguagens(texto) -> dict[str, float]:
    out: dict[str, float] = {}
    for parte in str(texto or "").split(";"):
        if "=" in parte:
            chave, valor = parte.split("=", 1)
            try:
                out[chave] = float(valor)
            except ValueError:
                pass
    return out


def ultimo_snapshot(pasta: Path = PASTA_SONAR) -> tuple[dict | None, str]:
    arquivos = sorted(Path(pasta).glob("sonar-*.json"))
    if not arquivos:
        return None, ""
    return json.loads(arquivos[-1].read_text(encoding="utf-8")), arquivos[-1].name


def filtrar_projetos(repos: list[str] | str | None, cfg: ConfigColeta) -> list[str]:
    if not repos:
        return list(cfg.sonar_projetos)
    repos_norm = set(normalizar_repositorios(repos, cfg))
    filtrados = [
        proj for proj in cfg.sonar_projetos if (proj.split("_", 1)[1] if "_" in proj else proj) in repos_norm
    ]
    return filtrados if filtrados else list(cfg.sonar_projetos)


def projetos_com_erro(snap: dict, projetos_alvo: list[str]) -> list[str]:
    alvo = set(projetos_alvo)
    return [
        p.get("repositorio") or p.get("key")
        for p in snap.get("projetos", [])
        if p.get("key") in alvo and p.get("erro")
    ]


def coletar_snapshot(
    cliente: SonarClient,
    projetos: list[str],
    branch: str | None,
    busca: str = "",
    agora: datetime | None = None,
    log=print,
) -> dict:
    agora = agora or datetime.now(UTC)
    avisos: list[str] = []
    if not projetos and busca:
        projetos = cliente.descobrir_projetos(busca)
        log(f"{len(projetos)} projetos encontrados na organização")

    saida: list[dict] = []
    for chave in projetos:
        repo = chave.split("_", 1)[1] if "_" in chave else chave
        registro: dict = {"key": chave, "repositorio": repo, "branch": branch}
        try:
            try:
                medidas = cliente.medidas(chave, branch)
            except SonarError as erro:
                if branch and "branch" in str(erro).lower():
                    avisos.append(f"{repo}: sem análise da branch {branch}; usada a branch principal.")
                    registro["branch"] = None
                    medidas = cliente.medidas(chave, None)
                else:
                    raise
            branch_usada = registro["branch"]
            registro["linguagens"] = _linguagens(medidas.pop("ncloc_language_distribution", None))
            status_gate = medidas.pop("alert_status", None)
            registro["medidas"] = medidas
            registro["historico"] = cliente.historico(chave, branch_usada)
            registro["quality_gate"] = cliente.quality_gate(chave, branch_usada)
            if not registro["quality_gate"].get("status") and status_gate:
                registro["quality_gate"]["status"] = status_gate
            registro["issues"] = cliente.issues_abertas(chave, branch_usada)
            try:
                registro["issues"]["graves"] = cliente.issues_graves(chave, branch_usada)
            except SonarError as erro:
                avisos.append(f"{repo}: lista de issues BLOCKER/CRITICAL indisponível ({erro})")
            try:
                registro["arquivos"] = cliente.arquivos(chave, branch_usada)
            except SonarError as erro:
                avisos.append(f"{repo}: medidas por arquivo indisponíveis ({erro})")
            qtd_arqs = len((registro.get("arquivos") or {}).get("linhas", []))
            log(
                f"  {repo}: {len(medidas)} métricas, {qtd_arqs} arquivos, "
                f"Quality Gate {registro['quality_gate'].get('status')}"
            )
        except SonarAuthError:
            raise
        except SonarError as erro:
            registro["erro"] = str(erro)
            avisos.append(f"{repo}: {erro}")
            log(f"  {repo}: falhou ({erro})")
        saida.append(registro)

    return {
        "versao": 1,
        "fonte": f"SonarCloud Web API ({cliente.url})",
        "organizacao": cliente.organizacao,
        "branch": branch,
        "coletado_em": agora.astimezone(UTC).isoformat(timespec="seconds"),
        "requisicoes": cliente.requisicoes,
        "projetos": saida,
        "avisos": avisos,
    }


def executar(
    cfg: ConfigColeta | None = None,
    *,
    pasta: Path = PASTA_SONAR,
    repos: list[str] | str | None = None,
    cliente: SonarClient | None = None,
    agora: datetime | None = None,
    log=print,
) -> Path:
    cfg = cfg or carregar_config()
    if cliente is None:
        carregar_env()
        cliente = SonarClient.do_ambiente(url=cfg.sonar.url, organizacao=cfg.sonar_organizacao)

    projetos_alvo = filtrar_projetos(repos, cfg)
    log(f"Projetos SonarCloud a coletar ({len(projetos_alvo)}): {', '.join(projetos_alvo)}")

    snap = coletar_snapshot(cliente, projetos_alvo, cfg.sonar.branch, cfg.sonar_busca, agora=agora, log=log)
    falhas = projetos_com_erro(snap, projetos_alvo)
    snap_antigo, nome_antigo = ultimo_snapshot(pasta)

    if set(projetos_alvo) < set(cfg.sonar_projetos) and snap_antigo and "projetos" in snap_antigo:
        keys_novas = {p["key"] for p in snap["projetos"]}
        preservados = [p for p in snap_antigo["projetos"] if p.get("key") not in keys_novas]
        snap["projetos"].extend(preservados)
        snap["projetos"].sort(key=lambda p: p.get("key", ""))
        log(f"Mesclados {len(preservados)} projetos do snapshot anterior ({nome_antigo})")

    for repo in falhas:
        erro = next(
            (p.get("erro") for p in snap["projetos"] if (p.get("repositorio") or p.get("key")) == repo),
            "",
        )
        alertas.falha(f"SonarCloud {repo}", f"projeto não coletado ({erro})")
    for aviso_msg in snap.get("avisos", []):
        if not any(aviso_msg.startswith(f"{repo}:") for repo in falhas):
            alertas.aviso("SonarCloud", aviso_msg)

    if snap_antigo and nome_antigo and mesmo_payload(snap, snap_antigo):
        log(f"Snapshot SonarCloud idêntico ao anterior ({nome_antigo}); gravação ignorada")
        if falhas:
            raise ColetaIncompleta(pasta / nome_antigo, falhas)
        return pasta / nome_antigo

    pasta.mkdir(parents=True, exist_ok=True)
    quando = (agora or datetime.now(UTC)).strftime("%Y-%m-%dT%H%M")
    destino = pasta / f"sonar-{quando}.json"
    destino.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"Gravado {destino.name} ({cliente.requisicoes} requisições)")
    if falhas:
        raise ColetaIncompleta(destino, falhas)
    return destino


def carregar_analises(arquivo: Path) -> dict:
    try:
        return json.loads(arquivo.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def pendentes(analises_atuais: dict, registradas: dict, forcar: bool = False) -> dict:
    return {
        projeto: analise
        for projeto, analise in analises_atuais.items()
        if analise.get("revisao")
        and (forcar or (registradas.get(projeto) or {}).get("revisao") != analise["revisao"])
    }


def executar_pendentes(
    cfg: ConfigColeta | None = None,
    *,
    pasta: Path = PASTA_SONAR,
    arquivo: Path | None = None,
    repos: list[str] | str | None = None,
    forcar: bool = False,
    cliente: SonarClient | None = None,
    agora: datetime | None = None,
    log=print,
) -> list[str]:
    cfg = cfg or carregar_config()
    if cliente is None:
        carregar_env()
        cliente = SonarClient.do_ambiente(url=cfg.sonar.url, organizacao=cfg.sonar_organizacao)

    arq_analises = arquivo or (pasta / "analises.json")
    registradas = carregar_analises(arq_analises)
    atuais = {proj: cliente.ultima_analise(proj) for proj in filtrar_projetos(repos, cfg)}
    novos = pendentes(atuais, registradas, forcar=forcar)
    if not novos:
        log("Nenhuma análise nova no SonarCloud")
        return []

    nomes = [proj.split("_", 1)[1] if "_" in proj else proj for proj in novos]
    log(f"Análises novas: {', '.join(nomes)}")
    falha: ColetaIncompleta | None = None
    try:
        executar(cfg, pasta=pasta, repos=nomes, cliente=cliente, agora=agora, log=log)
    except ColetaIncompleta as erro:
        falha = erro

    com_erro = set(falha.repos) if falha else set()
    for proj, analise in novos.items():
        nome_repo = proj.split("_", 1)[1] if "_" in proj else proj
        if nome_repo not in com_erro:
            registradas[proj] = analise

    arq_analises.parent.mkdir(parents=True, exist_ok=True)
    arq_analises.write_text(
        json.dumps(registradas, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    if falha:
        raise falha
    return nomes
