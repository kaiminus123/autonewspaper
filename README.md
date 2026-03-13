# vibe-autonewspaper
Automatic daily newspaper script about various subjects

## Usage

1) Install dependencies

```bash
pip install -r requirements.txt
```

2) Set your OpenAI API key

Option A — in config file:

Edit `config/topics.json` and set `openai_api_key`.

Option B — environment variable (Windows PowerShell)

```powershell
$env:OPENAI_API_KEY="YOUR_KEY"
```

3) Edit topics and settings

`config/topics.json`

If you are starting fresh, copy the template first:

```bash
cp config/topics.template.json config/topics.json
```

4) Generate today's edition

```bash
python scripts/generate.py
```

The latest edition is written to `public/index.html` and an archive is stored in `public/editions/`.
The raw data for each edition is stored in `data/editions/`.

## Modes (short/long)

You can control the length per topic with modes in `config/topics.json`.

```json
"default_mode": "short",
"modes": {
  "short": { "items_per_topic": 4, "summary_sentences": 1 },
  "long": { "items_per_topic": 6, "summary_sentences": 3 }
},
"topics": [
  { "name": "France", "query": "politique, société, économie", "mode": "long" },
  { "name": "Monde", "query": "géopolitique, diplomatie" }
]
```

You can also override per topic with `items_per_topic` or `summary_sentences`.


## Daily scheduler (Windows)

Create a daily task at 07:00:

```powershell
.\scripts\schedule.ps1 -Time "07:00" -TaskName "VibeAutoNewspaper"
```

Remove the task:

```powershell
.\scripts\unschedule.ps1 -TaskName "VibeAutoNewspaper"
```

Make sure the task can access your `OPENAI_API_KEY` environment variable. If you want it persisted at user level:

```powershell
setx OPENAI_API_KEY "YOUR_KEY"
```

## Linux usage

1) Install dependencies

```bash
pip install -r requirements.txt
```

2) Set your OpenAI API key

Option A — in config file:

Edit `config/topics.json` and set `openai_api_key`.

Option B — environment variable:

```bash
export OPENAI_API_KEY="YOUR_KEY"
```

3) Generate today's edition

```bash
python3 scripts/generate.py
```

### Daily scheduler (Linux cron)

Edit your crontab:

```bash
crontab -e
```

Run every day at 07:00:

```cron
0 7 * * * /usr/bin/env OPENAI_API_KEY="YOUR_KEY" python3 /path/to/vibe-autonewspaper/scripts/generate.py
```
