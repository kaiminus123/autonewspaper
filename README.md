# Autonewspaper

Un journal quotidien sur les sujets qui t'intéressent, fabriqué à partir des flux RSS de la presse française.
**Gratuit : pas d'IA, pas de clé d'API, pas de compte.**

## Démarrer (Windows)

Double-clique sur `journal.bat`. La première fois, il installe ce qu'il faut (Python 3.11 ou plus récent requis),
puis il génère l'édition du jour et l'ouvre dans le navigateur.

Pour choisir tes sujets, copie `config/topics.template.json` vers `config/topics.json` et modifie-le.

## Choisir ses sujets

```json
"topics": [
  { "name": "France", "categories": ["politique", "societe", "economie"], "mode": "long" },
  { "name": "Vélo", "keywords": ["vélo", "cyclisme"], "exclude": ["dopage"] },
  { "name": "Mon blog préféré", "feeds": ["https://exemple.fr/feed"] }
]
```

| Réglage | Effet |
| --- | --- |
| `categories` | Rubriques du catalogue : `une`, `politique`, `societe`, `economie`, `monde`, `tech`, `ia`, `programmation`, `sciences`, `sante`, `environnement`, `sport`, `culture`, `cinema`, `jeux-video` |
| `keywords` | Mots cherchés dans toutes les sources et dans Bing Actualités. Accents et pluriels sont ignorés |
| `feeds` | Tes propres flux RSS ou Atom |
| `exclude` | Mots qui écartent un article s'ils sont dans le titre (aussi possible pour tout le journal) |
| `mode` | `short` ou `long`, à définir dans `modes` : nombre d'articles et de phrases par résumé |

Ces réglages se combinent. Les réglages généraux sont `edition_title`, `max_age_hours` (fraîcheur souhaitée, 36 h par
défaut, élargie si un sujet manque d'articles) et `keep_images_days` (durée de conservation des photos, 0 = toujours).

L'ancien réglage `query` fonctionne encore. Les réglages liés à OpenAI sont ignorés.

Les sources de chaque rubrique sont dans `config/sources.json`.

## Comment les articles sont choisis

1. Tous les flux sont lus en parallèle.
2. Les articles qui parlent du même événement sont regroupés : plus il y a de rédactions, plus le sujet monte.
3. La fraîcheur et tes mots-clés complètent la note. Un même média ou un même feuilleton ne peut pas tout occuper.
4. Les articles déjà parus dans les quatre derniers jours ne reviennent pas.

Le résumé est le chapô écrit par la rédaction, jamais un texte inventé.

La photo est celle que le média publie avec l'article. Elle est téléchargée, contrôlée (taille, logos, visuels génériques
répétés), puis gardée dans `public/images/`. Sans bonne photo, l'article s'affiche en texte seul.

## Commandes

```powershell
.venv\Scripts\python -m journal                # générer l'édition du jour
.venv\Scripts\python -m journal --open         # ... et l'ouvrir
.venv\Scripts\python -m journal --render-only  # refaire les pages après une modification du style
.venv\Scripts\python -m journal --check        # tester toutes les sources
.venv\Scripts\python -m unittest               # lancer les tests
```

Le résultat est dans `public/index.html`, les archives dans `public/editions/`, les données dans `data/editions/`
et le compte rendu des exécutions dans `data/journal.log`.

## Tous les matins

```powershell
powershell -ExecutionPolicy Bypass -File scripts\schedule.ps1 -Time "07:00"
powershell -ExecutionPolicy Bypass -File scripts\unschedule.ps1
```

Si le PC est éteint à l'heure prévue, l'édition se fait au démarrage suivant.

Sous Linux ou macOS :

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m journal
# crontab -e
0 7 * * * /chemin/Autonewspaper/.venv/bin/python /chemin/Autonewspaper/scripts/generate.py
```

## Usage personnel

Les titres, chapôs et photos appartiennent aux médias cités. Ne mets pas le dossier `public/` en ligne.
