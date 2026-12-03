"""vault_lib — moved to `aios.vault.vault_lib`; this path stays so `import vault_lib` still works.

An alias, not a copy: the module that `import vault_lib` binds *is* `aios.vault.vault_lib`,
so a script in `vault/local/` or a module's tool that reads or patches one of its globals
sees the same value the aios tools do. Not a CLI — import it.
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

import aios.vault.vault_lib  # noqa: E402

sys.modules[__name__] = aios.vault.vault_lib
