from pathlib import Path
from typing import Dict

import yaml


class ConfigReader:
    def __init__(self, config_rel_path: str, config_abs_path=None, rel_path=True):
        assert rel_path or config_abs_path, (
            "Either relative or absolute path to config file must be provided."
        )
        if rel_path:
            self.config_path = Path(__file__).parent.parent.joinpath(config_rel_path)
        elif config_abs_path:
            self.config_path = Path(config_abs_path)

    def get_config(self) -> Dict[str, str]:
        with open(self.config_path) as config_file:
            config = yaml.safe_load(config_file)

        return config
