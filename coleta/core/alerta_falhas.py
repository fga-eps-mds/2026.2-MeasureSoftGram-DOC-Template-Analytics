"""Último passo do workflow ``coleta-dados.yml``: consolida falhas e avisos da execução.

Usa apenas a biblioteca padrão para rodar mesmo quando a instalação de dependências falha.
"""

from __future__ import annotations

import os

from coleta.core import alertas

PASSOS: dict[str, tuple[str, str]] = {
    "deps": (
        "Instalar dependências",
        "pyproject.toml / uv.lock ou o PyPI fora do ar. Nada foi coletado.",
    ),
    "fontes": (
        "Validar coleta.yml",
        "erro de sintaxe ou validação Pydantic em coleta.yml (confira campos, datas e fontes).",
    ),
    "github": (
        "Coletar dados do GitHub",
        "limite de requisições do GITHUB_TOKEN e os nomes dos repositórios em coleta.yml.",
    ),
    "sonar": (
        "Coletar dados do SonarCloud",
        "secret SONAR_TOKEN, organização e nomes dos projetos em coleta.yml.",
    ),
    "releases": (
        "Coletar dados de Releases",
        "GITHUB_TOKEN, SONAR_TOKEN e tags publicadas nos repositórios de coleta.yml.",
    ),
    "zenhub": (
        "Coletar dados do ZenHub",
        "secret ZENHUB_API_KEY e fontes.zenhub.workspace em coleta.yml.",
    ),
    "testes": (
        "Testes e lint",
        "os dados desta coleta NÃO foram commitados; verifique o artefato dados-coleta-<run_id>.",
    ),
    "commit": (
        "Commitar os dados",
        "push recusado (proteção da branch ou conflito). A próxima execução tenta novamente.",
    ),
}


def passos_com_falha(ambiente: dict[str, str] | os._Environ[str]) -> list[str]:
    return [passo for passo in PASSOS if ambiente.get(f"PASSO_{passo.upper()}") == "failure"]


def resumo(passos: list[str], registros: list[dict]) -> str:
    falhas = [r for r in registros if r["nivel"] == "falha"]
    avisos = [r for r in registros if r["nivel"] == "aviso"]
    linhas = ["### Falhas e avisos"]
    if not passos and not falhas:
        linhas.append("Nenhuma falha.")
    for passo in passos:
        nome, conferir = PASSOS[passo]
        linhas.append(f"- :x: **{nome}** falhou. Conferir: {conferir}")
    linhas += [f"- :x: **{f['fonte']}**: {f['mensagem']}" for f in falhas]
    if avisos:
        linhas += ["", "Avisos:"] + [f"- :warning: {a['fonte']}: {a['mensagem']}" for a in avisos]
    return "\n".join(linhas) + "\n"


def executar(ambiente: dict[str, str] | os._Environ[str] | None = None) -> int:
    env = ambiente if ambiente is not None else os.environ
    passos = passos_com_falha(env)
    registros = alertas.ler(env.get(alertas.VARIAVEL))
    texto = resumo(passos, registros)
    print(texto)
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as arq:
            arq.write(texto)
    if passos or any(r["nivel"] == "falha" for r in registros):
        print("::error title=Coleta de dados::a coleta teve falhas; ver o resumo da execução")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(executar())
