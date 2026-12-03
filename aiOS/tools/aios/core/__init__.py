"""What every aios domain may share: the config, git, and the commit convention."""
from aios.core.config import AIOS_DIR, CONFIG_PATH, REPO_ROOT, Config
from aios.core.git import Git, GitError

__all__ = ['AIOS_DIR', 'CONFIG_PATH', 'REPO_ROOT', 'Config', 'Git', 'GitError']
