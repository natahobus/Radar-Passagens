"""Módulo do WhatsApp: manda o alerta para o seu próprio número.

Usa o CallMeBot, um serviço gratuito para uso pessoal: você autoriza uma vez,
recebe uma apikey e ele passa a entregar mensagens só para o seu número.
A apikey vai na URL, por isso essa URL nunca é impressa em log.
"""
import html
import re

from rede import requisitar

URL_CALLMEBOT = "https://api.callmebot.com/whatsapp.php"


def html_para_whatsapp(texto):
    """O Telegram entende <b>negrito</b>; o WhatsApp usa *negrito*."""
    texto = re.sub(r"</?b>", "*", texto)
    texto = re.sub(r"</?i>", "_", texto)
    texto = re.sub(r"<[^>]+>", "", texto)      # remove qualquer outra marcação
    return html.unescape(texto)


def enviar(sessao, telefone, apikey, texto):
    """Devolve True se o CallMeBot aceitou a mensagem."""
    parametros = {"phone": telefone, "apikey": apikey, "text": html_para_whatsapp(texto)}
    resposta = requisitar(sessao, "GET", URL_CALLMEBOT, "WhatsApp (CallMeBot)", params=parametros)
    # O CallMeBot responde 200 com uma página de texto; erros de apikey vêm escritos nela.
    return resposta is not None and "APIKey is invalid" not in resposta.text
