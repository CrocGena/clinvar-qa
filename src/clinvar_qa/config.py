"""Configure the ClinVar loader and the source metadata it records.

The source URL comes from config/settings.yaml. DATABASE_URL points to the
database the loader writes to, and FILE_SHA256 supplies the source checksum
recorded for the import run.
"""

import os
import pathlib

import yaml

ROOT_DIR = pathlib.Path(__file__).parent.parent.parent

with (ROOT_DIR / "config" / "settings.yaml").open(encoding="utf-8") as config_file:
    _cfg = yaml.safe_load(config_file)

SOURCE_URL = _cfg["data"]["source_url"]
DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://clinvar_admin:changeme@localhost:5432/clinvar",
)
SHA256 = os.getenv(
    "FILE_SHA256",
    "dcaceeef53664d137d1166da43685d46e1c5684269fc3217016c1c07607b33ac",
)
