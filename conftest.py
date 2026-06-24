# conftest.py — project-level pytest configuration
# Makes the src/etl directory importable from any test file
# without needing to install the package.

import sys
from pathlib import Path

# Add src/etl to the import path so test files can do:
#   from normaliser import normalize_year
# rather than relative imports (which don't work well with pytest discovery)
sys.path.insert(0, str(Path(__file__).parent / 'src' / 'etl'))
