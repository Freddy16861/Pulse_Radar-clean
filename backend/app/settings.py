from pathlib import Path
import os
import yaml

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get('PULSERADAR_DATA_DIR', ROOT / 'data')).resolve()

def _merge(base, extra):
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base

# config/app.yaml is the shared default; config/app.local.yaml (not committed) overrides it per machine, e.g. the timezone.
CONFIG = yaml.safe_load((ROOT / 'config/app.yaml').read_text(encoding='utf-8'))
if (ROOT / 'config/app.local.yaml').exists():
    _merge(CONFIG, yaml.safe_load((ROOT / 'config/app.local.yaml').read_text(encoding='utf-8')))

def source_defaults():
    return yaml.safe_load((ROOT / 'config/sources.yaml').read_text(encoding='utf-8'))['sources']
