"""Único módulo que faz requisições HTTP."""
import logging
import time

import requests

TEMPO_LIMITE = (5, 30)          # conectar, receber
ESPERAS = [1, 2, 4]
USER_AGENT = "radar-passagens/1.0 (projeto academico UniSenac)"

log = logging.getLogger("radar.rede")


def criar_sessao():
    sessao = requests.Session()
    sessao.headers.update({"User-Agent": USER_AGENT})
    return sessao


def requisitar(sessao, metodo, url, descricao, **opcoes):
    """Devolve a resposta ou None. Só repete em timeout, falha de conexão ou 5xx.

    A URL não vai para o log porque a do Telegram tem o token.
    """
    opcoes.setdefault("timeout", TEMPO_LIMITE)
    for tentativa, espera in enumerate([0] + ESPERAS, start=1):
        if espera:
            log.info("%s: nova tentativa em %d s", descricao, espera)
            time.sleep(espera)
        try:
            resposta = sessao.request(metodo, url, **opcoes)
        except requests.Timeout:
            log.warning("%s: o servidor demorou demais (tentativa %d)", descricao, tentativa)
            continue
        except requests.ConnectionError:
            log.warning("%s: não foi possível conectar (tentativa %d)", descricao, tentativa)
            continue

        if resposta.status_code >= 500:
            log.warning("%s: erro %d no servidor (tentativa %d)", descricao,
                        resposta.status_code, tentativa)
            continue
        if resposta.status_code == 429:
            log.error("%s: limite de requisições atingido (429). Tente mais tarde.", descricao)
            return None
        if resposta.status_code in (401, 403):
            log.error("%s: credencial recusada (%d). Confira o .env.", descricao,
                      resposta.status_code)
            return None
        if resposta.status_code >= 400:
            log.error("%s: pedido recusado com código %d.", descricao, resposta.status_code)
            return None
        return resposta

    log.error("%s: desisti depois de %d tentativas.", descricao, len(ESPERAS) + 1)
    return None


def mascarar(segredo):
    if not segredo:
        return "(vazio)"
    if len(segredo) <= 8:
        return "*" * len(segredo)
    return f"{segredo[:4]}...{segredo[-4:]}"
