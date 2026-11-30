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


_CODIGO = re.compile(r"([A-Za-z])\s*-?\s*(\d{1,2})")


def normalizar_codigo_lote(texto: str | None) -> str:
    """'j16', 'J 16' ou 'J-16' viram 'J16'. Levanta ValueError (mensagem pronta) se não for um lote."""
    m = _CODIGO.fullmatch((texto or "").strip())
    if not m:
        raise ValueError(f"Código de lote inválido: {texto!r}. Use a quadra e o número, como J16.")
    return f"{m.group(1).upper()}{m.group(2).zfill(2)}"


_CODIGO = re.compile(r"([A-Za-z])\s*-?\s*(\d{1,2})")


def normalizar_codigo_lote(texto: str | None) -> str:
    """'j16', 'J 16' ou 'J-16' viram 'J16'. Levanta ValueError (mensagem para o usuário) se não for um lote."""
    m = _CODIGO.fullmatch((texto or "").strip())
    if not m:
        raise ValueError(f"Código de lote inválido: {texto!r}. Use a quadra e o número, como J16.")
    return f"{m.group(1).upper()}{m.group(2).zfill(2)}"


def completar_inscricao(valor: str | None) -> str:
    """Completa com zeros à esquerda (o Excel os perde). Levanta ValueError se não for numérica."""
    texto = str(valor).strip() if valor is not None else ""
    if texto.endswith(".0"):
        texto = texto[:-2]
    if not texto.isdigit() or len(texto) > TAMANHO_INSCRICAO:
        raise ValueError(f"Inscrição inválida: {valor!r}")
    return texto.zfill(TAMANHO_INSCRICAO)
