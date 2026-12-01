"""Módulo de desejos: para onde a pessoa quer ir e por quanto.

Guarda a lista em JSON, conhece os destinos do YAML e decide se uma promoção
combina com algum desejo. Não sabe nada de HTTP nem de Telegram.
"""
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

import yaml

PASTA_DADOS = Path(__file__).resolve().parent / "dados"
ARQUIVO_DESEJOS = PASTA_DADOS / "desejos.json"
ARQUIVO_DESTINOS = PASTA_DADOS / "destinos.yaml"


def normalizar(texto):
    """Minúsculas e sem acento: 'Lisboa, PORTUGAL' e 'lisboa portugal' ficam iguais."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


def carregar_destinos(caminho=ARQUIVO_DESTINOS):
    """Lê o YAML de destinos com safe_load (o load comum pode executar código)."""
    with open(caminho, encoding="utf-8") as arquivo:
        bruto = yaml.safe_load(arquivo) or {}
    destinos = {}
    for nome, dados in bruto.items():
        if not isinstance(dados, dict) or "apelidos" not in dados:
            raise ValueError(f"Destino '{nome}' sem a lista de apelidos em {caminho}")
        destinos[normalizar(nome)] = {
            "iata": str(dados.get("iata", "")).upper() or None,
            "apelidos": [normalizar(a) for a in dados["apelidos"]] + [normalizar(nome)],
        }
    return destinos


def carregar_desejos(caminho=None):
    """Lista de desejos. Arquivo ausente ou corrompido vira lista vazia, sem quebrar."""
    caminho = caminho or ARQUIVO_DESEJOS
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            return json.load(arquivo)
    except FileNotFoundError:
        return []
    except json.JSONDecodeError:
        # Não apagamos o arquivo ruim: renomeamos para a pessoa poder conferir.
        Path(caminho).rename(Path(caminho).with_suffix(".corrompido.json"))
        return []


def salvar_desejos(desejos, caminho=None):
    caminho = caminho or ARQUIVO_DESEJOS
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as arquivo:
        json.dump(desejos, arquivo, indent=2, ensure_ascii=False)


def adicionar_desejo(desejos, destino, preco_max, destinos_conhecidos):
    """Acrescenta ou atualiza um desejo. Devolve (desejos, mensagem para a pessoa)."""
    chave = normalizar(destino)
    if preco_max <= 0:
        return desejos, "O preço máximo precisa ser maior que zero."

    conhecido = destinos_conhecidos.get(chave)
    novo = {
        "destino": chave,
        "preco_max": preco_max,
        "iata": conhecido["iata"] if conhecido else None,
        "criado_em": datetime.now().isoformat(timespec="seconds"),
    }
    # Se já existia, substitui: o último preço informado é o que vale.
    desejos = [d for d in desejos if d["destino"] != chave] + [novo]

    aviso = ""
    if not conhecido:
        aviso = ("\n(Destino fora da minha lista: vou procurar o nome nas promoções, "
                 "mas não consigo consultar o Google Flights para ele.)")
    return desejos, f"Anotado: {destino.title()} até R$ {formatar_reais(preco_max)}.{aviso}"


def remover_desejo(desejos, destino):
    chave = normalizar(destino)
    restantes = [d for d in desejos if d["destino"] != chave]
    if len(restantes) == len(desejos):
        return desejos, f"Não encontrei {destino} na sua lista."
    return restantes, f"Removido: {destino.title()}."


# ---------------------------------------------------------------------------
# Preços e combinação
# ---------------------------------------------------------------------------

PADRAO_PRECO = re.compile(r"R\$\s*([\d.]+(?:,\d{1,2})?)")


def extrair_precos(texto):
    """Encontra todos os valores em reais de um texto: 'R$ 3.067' vira 3067.0."""
    precos = []
    for valor in PADRAO_PRECO.findall(texto):
        numero = valor.replace(".", "").replace(",", ".")
        try:
            precos.append(float(numero))
        except ValueError:
            continue
    return precos


def formatar_reais(valor):
    """3067.5 vira '3.067,50' e 3067.0 vira '3.067'."""
    inteiro = f"{int(valor):,}".replace(",", ".")
    centavos = round((valor - int(valor)) * 100)
    return f"{inteiro},{centavos:02d}" if centavos else inteiro


def apelidos_do_desejo(desejo, destinos_conhecidos):
    conhecido = destinos_conhecidos.get(desejo["destino"])
    return conhecido["apelidos"] if conhecido else [desejo["destino"]]


def combinar(promocao, desejos, destinos_conhecidos):
    """Devolve os desejos atendidos por uma promoção.

    Regras: (1) algum apelido do destino aparece no título como palavra inteira;
    (2) o título tem um preço; (3) o menor preço do título cabe no orçamento.
    """
    titulo = normalizar(promocao["titulo"])
    precos = extrair_precos(promocao["titulo"])
    if not precos:
        return []  # promoção sem preço no título não dá para comparar
    menor = min(precos)

    atendidos = []
    for desejo in desejos:
        for apelido in apelidos_do_desejo(desejo, destinos_conhecidos):
            if re.search(rf"\b{re.escape(apelido)}\b", titulo):
                if menor <= desejo["preco_max"]:
                    atendidos.append({**desejo, "preco_encontrado": menor})
                break
    return atendidos
