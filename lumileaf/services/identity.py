"""Keep the library and its system keyring namespace together across upgrades."""
from pathlib import Path

from platformdirs import user_data_dir

APP_NAME = "LumiLeaf"
LEGACY_NAME = "PaperReader"


def storage_identity():
    """Reuse existing libraries in place, including absolute research and token paths."""
    current = Path(user_data_dir(APP_NAME, appauthor=False))
    previous = Path(user_data_dir(LEGACY_NAME, appauthor=False))
    if not current.exists() and previous.is_dir():
        return previous, LEGACY_NAME
    return current, APP_NAME


DATA_DIR, KEYRING_SERVICE = storage_identity()
