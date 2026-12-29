import datetime
import html
import json
import os
import re
import urllib.parse
import requests

# Configurações vindas dos Secrets do GitHub
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

# 1. Órgão principal: traz tudo (exceto IGNORAR_TERMOS)
ORGAOS_COMPLETOS = [
    "Ministério da Agricultura e Pecuária",
]

# 2. Órgãos externos: traz apenas se contiver algum dos TERMOS_EXTERNOS
ORGAOS_EXTERNOS = [
    "Casa Civil",
    "Presidência da República",
    "Ministério do Planejamento e Orçamento",
    "Ministério da Gestão e da Inovação em Serviços Públicos",
    "Ministério das Relações Exteriores",
]

TERMOS_EXTERNOS = [
    "Ministério da Agricultura e Pecuária",
    "SCRI",
    "DNTS",
    "crédito suplementar",
    "crédito extraordinário",
    "fitossanitário",
    "sanitário",
    "agropecuário",
]

SECOES = ["do1", "do2"]  # Seção 1 e Seção 2

IGNORAR_TERMOS = [
    "aposentadoria",
    "pensão",
    "retificação",
    "fiscal de contrato",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
}


def buscar_dou_orgao(orgao: str, termos_obrigatorios: list[str] | None = None) -> list[dict]:
    """Busca publicações do dia no DOU para um órgão específico."""
    query = urllib.parse.quote(orgao)
    url = (
        f"https://www.in.gov.br/consulta/-/buscar/dou?"
        f"q={query}&s=todos&exactDate=dia&sortType=0"
    )

    resp = None
    for tentativa in range(1, 4):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=90)
            resp.raise_for_status()
            break
        except requests.exceptions.RequestException as e:
            print(f"Tentativa {tentativa} falhou para {orgao}: {e}")
            if tentativa == 3:
                return []

    match = re.search(
        r'<script id="_br_com_seatecnologia_in_buscadou_BuscaDouPortlet_params"[^>]*>(.*?)</script>',
        resp.text,
        re.DOTALL,
    )
    if not match:
        return []

    dados = json.loads(match.group(1))
    itens = dados.get("jsonArray", [])

    resultados = []
    for item in itens:
        pub_name = item.get("pubName", "").lower()
        if not any(pub_name.startswith(s) for s in SECOES):
            continue

        hierarchy = item.get("hierarchyStr", "")
        if orgao.lower() not in hierarchy.lower():
            continue

        titulo = html.unescape(re.sub(r"<[^>]+>", "", item.get("title", "")))
        resumo = html.unescape(re.sub(r"<[^>]+>", "", item.get("content", "")))
        texto_completo = f"{titulo} {resumo}".lower()

        if any(termo.lower() in texto_completo for termo in IGNORAR_TERMOS):
            continue

        if termos_obrigatorios:
            if not any(t.lower() in texto_completo for t in termos_obrigatorios):
                continue

        url_title = item.get("urlTitle", "")
        link = f"https://www.in.gov.br/en/web/dou/-/{url_title}" if url_title else ""

        secao_label = "Seção 1" if pub_name.startswith("do1") else "Seção 2"
        resultados.append({
            "orgao": orgao,
            "secao": secao_label,
            "titulo": titulo.strip(),
            "resumo": resumo.strip()[:200],
            "link": link,
        })

    return resultados


def enviar_telegram(mensagem: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": mensagem,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    resp = requests.post(url, json=payload, timeout=30)
    resp.raise_for_status()


def enviar_em_blocos(cabecalho: str, itens: list[dict]) -> None:
    bloco = cabecalho + "\n\n"
    for item in itens:
        linha = (
            f"<b>[{item['secao']} | {html.escape(item['orgao'])}]</b> "
            f"{html.escape(item['titulo'])}\n"
            f"{html.escape(item['resumo'])}...\n"
            f"<a href=\"{item['link']}\">Abrir ato</a>\n\n"
        )
        if len(bloco) + len(linha) > 3800:
            enviar_telegram(bloco)
            bloco = linha
        else:
            bloco += linha

    if bloco.strip():
        enviar_telegram(bloco)


def main():
    hoje = datetime.date.today().strftime("%d/%m/%Y")
    todos_resultados = []
    links_vistos = set()

    # Busca MAPA completo
    for orgao in ORGAOS_COMPLETOS:
        for item in buscar_dou_orgao(orgao, termos_obrigatorios=None):
            if item["link"] not in links_vistos:
                links_vistos.add(item["link"])
                todos_resultados.append(item)

    # Busca órgãos externos com filtro
    for orgao in ORGAOS_EXTERNOS:
        for item in buscar_dou_orgao(orgao, termos_obrigatorios=TERMOS_EXTERNOS):
            if item["link"] not in links_vistos:
                links_vistos.add(item["link"])
                todos_resultados.append(item)

    if not todos_resultados:
        print(f"Nenhuma publicação encontrada para {hoje} com os filtros atuais.")
        return

    cabecalho = f"<b>DOU Diário — {hoje}</b> ({len(todos_resultados)} atos encontrados)"
    enviar_em_blocos(cabecalho, todos_resultados)
    print(f"Enviados {len(todos_resultados)} itens para o Telegram.")


if __name__ == "__main__":
    main()
