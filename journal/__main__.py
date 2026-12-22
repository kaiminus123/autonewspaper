"""Ligne de commande : python -m journal [--open | --render-only | --check]"""
import argparse
import sys
import webbrowser
from datetime import datetime

from .config import CONFIG_PATH, ROOT, ConfigError, load_config

LOG_PATH = ROOT / "data" / "journal.log"


def make_logger():
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Le planificateur n'affiche rien : le journal d'exécution est la seule trace en cas de souci.
    if LOG_PATH.exists() and LOG_PATH.stat().st_size > 500_000:
        LOG_PATH.write_text("", encoding="utf-8")

    def log(message):
        if sys.stdout:
            print(message, flush=True)
        with LOG_PATH.open("a", encoding="utf-8") as file:
            file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")

    return log


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="journal", description="Génère le journal du jour, gratuitement.")
    parser.add_argument("--open", action="store_true", help="ouvrir le journal dans le navigateur à la fin")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--render-only", action="store_true", help="refaire les pages sans télécharger d'actualités")
    group.add_argument("--check", action="store_true", help="tester toutes les sources du catalogue")
    args = parser.parse_args()
    log = make_logger()

    try:
        from .edition import PUBLIC_DIR, EditionError, generate, load_editions, publish
    except ModuleNotFoundError as exc:
        log(f"Module manquant ({exc.name}). Lance : python -m pip install -r requirements.txt")
        return 1

    try:
        config = load_config()
        if args.check:
            from .feeds import fetch_all

            feeds = list({f.url: (f, False) for f in config.all_feeds + [f for t in config.topics for f in t.feeds]}.values())
            _, failures = fetch_all(feeds, log)
            log(f"{len(feeds) - len(failures)} sources sur {len(feeds)} répondent.")
            return 1 if failures else 0
        if args.render_only:
            editions = load_editions(log)
            publish(editions)
            log(f"{len(editions)} éditions remises en page.")
        else:
            if not CONFIG_PATH.exists():
                log("config/topics.json absent : utilisation du modèle config/topics.template.json.")
            edition = generate(config, log)
            log(f"Édition du {edition['date_human']} prête : {PUBLIC_DIR / 'index.html'}")
    except (ConfigError, EditionError) as exc:
        log(f"Erreur : {exc}")
        return 1
    if args.open:
        webbrowser.open((PUBLIC_DIR / "index.html").as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
