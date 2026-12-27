import ast
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "agecs"


class TestStdlibOnly(unittest.TestCase):
    def test_no_third_party_imports_in_core(self):
        stdlib = sys.stdlib_module_names
        offenders = []
        for path in sorted(PACKAGE.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    if node.level:  # relative import inside the package
                        continue
                    modules = [node.module or ""]
                for module in modules:
                    top = module.split(".")[0]
                    if top and top not in stdlib and top != "agecs":
                        offenders.append(f"{path.relative_to(PACKAGE)}: {module}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
