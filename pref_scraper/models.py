from dataclasses import dataclass


@dataclass(frozen=True)
class DadosImovel:
    bairro: str
    quadra: str
    lote: str
    logradouro: str
    numero: str
    complemento: str
    nome_proprietario: str
    doc_proprietario: str

    @property
    def endereco_completo(self) -> str:
        logradouro, numero = self.logradouro.strip(), self.numero.strip()
        endereco = f"{logradouro}, {numero}" if logradouro and numero else logradouro
        for parte in (self.complemento, self.bairro):
            if parte.strip():
                endereco += f" - {parte.strip()}" if endereco else parte.strip()
        return endereco


@dataclass(frozen=True)
class InformacoesImovel:
    quadra: str
    lote: str
    nome_proprietario: str
    existe_debito: bool
    doc_proprietario: str = ""
