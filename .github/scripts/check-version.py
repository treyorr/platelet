"""The version is the same in pyproject.toml and platelet.__version__, and in the tag if a release is made of one."""

import os
import re
import sys
import tomllib
from pathlib import Path

root = Path(__file__).resolve().parents[2]
project = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
package = re.search(r'^__version__ = "(.+)"$', (root / "src/platelet/__init__.py").read_text(), re.M).group(1)
versions = {"pyproject.toml": project, "platelet.__version__": package}
if os.environ.get("GITHUB_REF_TYPE") == "tag":
    versions["the tag"] = os.environ["GITHUB_REF_NAME"].removeprefix("v")
print(versions)
sys.exit(0 if len(set(versions.values())) == 1 else "the versions differ")
