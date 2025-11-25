## languageTagger

Utility for Semgrep deployments that infers the languages used by each project (based on the most recent full scan) and ensures every language appears as a project tag.

### Requirements
- Python 3.10+ (tested on macOS 14)
- `requests` library (`pip install requests`)
- Valid `SEMGREP_APP_TOKEN` with permission to read deployments/projects and manage tags

### Setup
```bash
cd /Users/chris.morris/Documents/GitHub/languageTagger
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip requests
```

### Usage
Run the script with your token scoped to the single command:
```bash
SEMGREP_APP_TOKEN=<your-token> python3 language_tagger.py
```

The script will:
1. Discover the deployment associated with the token.
2. Gather every project (with pagination).
3. Fetch the latest scan metrics per project to infer languages.
4. Add missing tags using the lowercase language name (e.g., `java`, `yaml`).

A log file (`language_tagger.log`) is written next to the script for auditing.

### EULA
Usage of this project is governed by `EULA.md`, which states that Christopher Morris and GPT-5.1 Codex co-developed the software and assume no responsibility for misuse or resulting issues. Read the EULA before distributing or modifying the project.

### Development Notes
- Adjust `logging` configuration in `_configure_logging` if you need different verbosity.
- Run `python3 -m pip install -r requirements.txt` if you later add a requirements file.
- Contributions should include updated docs and, when applicable, sample logs.

