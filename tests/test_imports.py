"""The public package must import without any training stack."""
import subprocess
import sys
import unittest


class ImportsTest(unittest.TestCase):
    def _run(self, code: str) -> str:
        out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                             text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-600:])
        return out.stdout.strip()

    def test_every_module_imports_and_pulls_in_no_training_stack(self):
        code = (
            "import importlib, pkgutil, sys, ssbu_gym\n"
            "for m in pkgutil.walk_packages(ssbu_gym.__path__, 'ssbu_gym.'):\n"
            "    importlib.import_module(m.name)\n"
            "bad = [n for n in ('torch', 'rl', 'ssbu_rl', 'tensorflow', 'jax')\n"
            "       if n in sys.modules]\n"
            "print(','.join(bad))\n")
        self.assertEqual(self._run(code), "", "training stack imported")

    def test_package_has_no_references_to_the_training_repo(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parents[1] / "src" / "ssbu_gym"
        bad = []
        for p in root.rglob("*.py"):
            for i, line in enumerate(p.read_text().splitlines(), 1):
                if ("ssbu_rl" in line or "from rl." in line
                        or "import rl" in line):
                    bad.append(f"{p.name}:{i}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
