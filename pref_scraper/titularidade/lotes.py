import re

TAMANHO_INSCRICAO = 16

# "QUARA" (erro de digitação) também vale: o que importa é QUA... <letra> LOTE <número>.
_LOTE = re.compile(r"\bQUA\w*\s+([A-Z])\s+LOTE\s+(\d+)", re.IGNORECASE)


def extrair_lotes(texto: str | None) -> list[str]:
    """Lê 'QUADRA X LOTE 99' (um ou vários) e devolve ['X99', ...], sem repetir. Ilegível: []."""
    if not texto:
        return []
    lotes: list[str] = []
    for quadra, numero in _LOTE.findall(str(texto)):
        codigo = f"{quadra.upper()}{numero.zfill(2)}"
        if codigo not in lotes:
            lotes.append(codigo)
    return lotes


def completar_inscricao(valor: str | None) -> str:
    """Completa com zeros à esquerda (o Excel os perde). Levanta ValueError se não for numérica."""
    texto = str(valor).strip() if valor is not None else ""
    if texto.endswith(".0"):
        texto = texto[:-2]
    if not texto.isdigit() or len(texto) > TAMANHO_INSCRICAO:
        raise ValueError(f"Inscrição inválida: {valor!r}")
    return texto.zfill(TAMANHO_INSCRICAO)
