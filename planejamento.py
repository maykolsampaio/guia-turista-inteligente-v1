import concurrent.futures
import re
from typing import Any

from google import genai

from config import GEMINI_KEY


def limpar_formato_texto(texto: str) -> str:
    """Remove símbolos residuais de markdown (asteriscos, negritos, etc.) e saudações."""
    if not texto:
        return ""

    # Remove asteriscos (** ou *), sublinhados, crases e hashtags de markdown
    texto_sem_md = re.sub(r"[*_`#]+", "", texto)

    # Filtra eventuais saudações introdutórias
    linhas = texto_sem_md.splitlines()
    linhas_finais: list[str] = []
    ignorar_intro = True

    for linha in linhas:
        linha_limpa = linha.strip()
        if not linha_limpa:
            if not ignorar_intro:
                linhas_finais.append("")
            continue

        # Inicia a captura ao encontrar os primeiros tópicos ou emojis
        if any(
            marcador in linha_limpa.upper()
            for marcador in [
                "🏛️",
                "🍲",
                "💡",
                "📍",
                "🍴",
                "✨",
                "1)",
                "2)",
                "3)",
                "PONTOS",
                "CULINÁRIA",
                "DICA",
            ]
        ):
            ignorar_intro = False

        if not ignorar_intro:
            # Substitui traços ou marcadores soltos de listas por emoji de localização
            linha_formatada = re.sub(r"^[-–•]\s*", "📍 ", linha_limpa)
            linhas_finais.append(linha_formatada)

    resultado = "\n".join(linhas_finais).strip()
    return resultado if resultado else texto_sem_md.strip()


def _gerar_com_gemini(client_ai: genai.Client, modelo: str, prompt: str) -> str | None:
    """Invoca o modelo do Gemini."""
    try:
        res = client_ai.models.generate_content(model=modelo, contents=prompt)
        if res and res.text:
            return str(res.text)
    except Exception:
        pass
    return None


def obter_guia_destino_com_diagnostico(destino: str) -> tuple[str, dict[str, Any]]:
    """Gera guia em formato textual puro com emojis usando a IA Gemini e retorna diagnóstico."""
    nome_alvo = destino.strip() if destino and destino.strip() else "Brasil"
    if GEMINI_KEY:
        try:
            client_ai = genai.Client(api_key=GEMINI_KEY)
            prompt = (
                f"Você é um especialista em turismo e cultura no Brasil.\n"
                f"Gere um guia turístico e gastronômico para o destino '{nome_alvo}'.\n\n"
                f"REGRAS ESTRITAS DE FORMATAÇÃO:\n"
                f"- NÃO use formatação Markdown (NÃO use asteriscos ** ou *, NÃO use sublinhados, hashtags ou crases).\n"
                f"- NÃO inclua introduções, saudações ou conclusões conversacionais (ex: NÃO diga 'Com certeza!', 'Aqui está').\n"
                f"- Escreva em formato TEXTUAL PURO, utilizando emojis temáticos para destacar cada item.\n\n"
                f"SIGA EXATAMENTE ESTA ESTRUTURA:\n\n"
                f"🏛️ PONTOS TURÍSTICOS PRINCIPAIS\n"
                f"📍 [Nome real da atração 1]: [Breve descrição objetiva]\n"
                f"📍 [Nome real da atração 2]: [Breve descrição objetiva]\n"
                f"📍 [Nome real da atração 3]: [Breve descrição objetiva]\n\n"
                f"🍲 CULINÁRIA E SABORES LOCAIS\n"
                f"🍴 [Prato ou bebida típica 1]: [Breve descrição dos ingredientes e sabor]\n"
                f"🍴 [Prato ou bebida típica 2]: [Breve descrição dos ingredientes e sabor]\n\n"
                f"💡 DICA DE OURO\n"
                f"✨ [Uma recomendação prática imperdível para o visitante aproveitar ao máximo]."
            )

            # Executa a chamada à IA com timeout estrito de 6s para evitar travamentos
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                for modelo in ["gemini-3.6-flash", "gemini-3.1-pro-preview"]:
                    future = executor.submit(_gerar_com_gemini, client_ai, modelo, prompt)
                    try:
                        texto_res = future.result(timeout=6.0)
                        if texto_res:
                            return limpar_formato_texto(texto_res), {
                                "status": "sucesso",
                                "modelo": modelo,
                                "mensagem": "Roteiro e culinária gerados com sucesso pela IA",
                                "fallback_utilizado": False,
                            }
                    except Exception:
                        continue
        except Exception:
            pass

    # Fallback estruturado em texto limpo com emojis
    texto_fallback = (
        f"🏛️ PONTOS TURÍSTICOS PRINCIPAIS\n"
        f"📍 Centros Históricos e Praças: Principais cartões-postais e pontos culturais de {destino}.\n"
        f"📍 Parques e Natureza: Áreas de preservação, mirantes e passeios ao ar livre.\n\n"
        f"🍲 CULINÁRIA E SABORES LOCAIS\n"
        f"🍴 Gastronomia Regional: Pratos típicos tradicionais e sabores característicos da região de {destino}.\n"
        f"🍴 Sobremesas e Bebidas Locais: Frutas da estação e doces típicos tradicionais.\n\n"
        f"💡 DICA DE OURO\n"
        f"✨ Planeje seus passeios pela manhã para aproveitar melhor o dia e consulte guias locais credenciados."
    )
    return texto_fallback, {
        "status": "fallback_utilizado",
        "modelo": "fallback_estatico",
        "mensagem": "IA indisponível ou tempo limite atingido. Guia de contingência aplicado com sucesso.",
        "fallback_utilizado": True,
    }


def obter_guia_destino(destino: str) -> str:
    """Gera guia em formato textual puro com emojis usando a IA Gemini."""
    texto, _ = obter_guia_destino_com_diagnostico(destino)
    return texto
