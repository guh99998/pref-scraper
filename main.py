import sys

from pref_scraper.cli import app

if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.argv.append("painel")  # `python main.py` sem argumentos abre o painel no navegador
    app()
