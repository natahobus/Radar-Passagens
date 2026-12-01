"""Módulo de rede: o único lugar do projeto que sabe o que é HTTP.

Concentra o timeout, o User-Agent e a política de novas tentativas. Os outros
módulos pedem "faça este GET" e recebem a resposta, ou None se não deu.
"""
import logging
import time

import requests

TEMPO_LIMITE = (5, 30)          # 5 s para conectar, 30 s para receber a resposta
ESPERAS = [1, 2, 4]             # recuo exponencial entre as tentativas, em segundos
USER_AGENT = "radar-passagens/1.0 (projeto academico UniSenac)"

log = logging.getLogger("radar.rede")


def criar_sessao():
    """Uma sessão só para o programa inteiro: reaproveita a conexão TLS."""
    sessao = requests.Session()
    sessao.headers.update({"User-Agent": USER_AGENT})
    return sessao


def requisitar(sessao, metodo, url, descricao, **opcoes):
    """Faz a requisição e devolve o objeto Response, ou None se falhar.

    Repete apenas quando faz sentido: timeout, falha de conexão ou erro 5xx
    (problema do outro lado, que pode passar). Diante de um 4xx não repete,
    porque o erro é do pedido e repetir daria o mesmo resultado.

    `descricao` é o nome amigável usado nos logs. A URL nunca vai para o log,
    porque a do Telegram carrega o token do bot dentro dela.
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
    """Mostra só as pontas de um segredo, para poder aparecer em tela ou log."""
    if not segredo:
        return "(vazio)"
    if len(segredo) <= 8:
        return "*" * len(segredo)
    return f"{segredo[:4]}...{segredo[-4:]}"
