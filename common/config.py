# Minimal key=value config parser (reused from MP1, generalised)

import os
from typing import Dict


def load_config(path: str, defaults: Dict[str, str]) -> Dict[str, str]:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Config file not found: {path}")

    config = dict(defaults)
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            config[key.strip()] = val.strip()
    return config
