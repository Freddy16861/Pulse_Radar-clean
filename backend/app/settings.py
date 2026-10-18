from pathlib import Path
import os
import yaml

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get('PULSERADAR_DATA_DIR', ROOT / 'data')).resolve()
CONFIG = yaml.safe_load((ROOT / 'config/app.yaml').read_text(encoding='utf-8'))

def source_defaults():
    return yaml.safe_load((ROOT / 'config/sources.yaml').read_text(encoding='utf-8'))['sources']
