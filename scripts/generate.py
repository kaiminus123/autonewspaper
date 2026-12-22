"""Raccourci utilisable depuis n'importe quel dossier (planificateur, cron)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from journal.__main__ import main

sys.exit(main())
