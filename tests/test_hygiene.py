from pathlib import Path
import re
import subprocess
import unittest

from helpers import ROOT


class LeanTreeContract(unittest.TestCase):
    def tracked_and_new_paths(self):
        output = subprocess.check_output(
            ["git", "-C", str(ROOT), "ls-files", "--cached", "--others",
             "--exclude-standard", "-z"])
        return {item.decode("utf-8") for item in output.split(b"\0") if item}

    def test_visible_topology_and_forbidden_families(self):
        paths = self.tracked_and_new_paths()
        top = {path.split("/", 1)[0] for path in paths}
        expected = {".gitignore", ".gitattributes", "CITATION.cff", "README.md", "hadronization",
                    "setup.sh", "config", "pipeline", "data", "tests", "docs", "provenance"}
        self.assertEqual(top, expected)
        stages = {path.split("/")[1] for path in paths
                  if path.startswith("pipeline/") and path.count("/") >= 2}
        self.assertEqual(stages, {"generate", "analyze", "query", "reduce", "plot"})
        self.assertFalse(any(path == "Makefile" or path.endswith("/Makefile")
                             for path in paths))

    def test_no_tracked_cache_or_build_products(self):
        paths = self.tracked_and_new_paths()
        forbidden_suffixes = (".pyc", ".so", ".d", ".pcm", ".o", ".dylib")
        self.assertFalse(any("__pycache__" in path.split("/") or
                             path.endswith(forbidden_suffixes) or
                             path.endswith(".DS_Store") for path in paths))

    def test_active_runtime_has_no_retired_selector_or_absolute_project_root(self):
        active = [
            ROOT / "hadronization", ROOT / "setup.sh",
            ROOT / "pipeline/generate/submit.py",
            ROOT / "pipeline/generate/runtime.py",
            ROOT / "pipeline/generate/study_contract.py",
            ROOT / "pipeline/generate/study_contract.hpp",
            ROOT / "pipeline/generate/validate_raw.cpp",
            ROOT / "pipeline/generate/producer.cpp",
            ROOT / "pipeline/generate/physics.hpp",
            ROOT / "pipeline/plot/render.cpp",
            *sorted((ROOT / "pipeline/plot").glob("*.py")),
            ROOT / "config/study.json",
            ROOT / "config/plot.json",
        ]
        text = "\n".join(path.read_text(encoding="utf-8") for path in active)
        for token in ("/Users/", "/data/alice/", "HF_SYS_",
                      "HADRONIZATION_BASE",
                      "HADRONIZATION_RESULTS_ROOT"):
            self.assertNotIn(token, text)
        self.assertNotRegex(text, r'os\.environ\s*\[\s*["\']HADRONIZATION_DATASET')
        self.assertNotRegex(text, r'os\.environ\.get\(\s*["\']HADRONIZATION_DATASET')
        for command in ((str(ROOT / "hadronization"), "generate", "--help"),
                        ("python3", str(ROOT / "pipeline/generate/submit.py"),
                         "plan", "--help")):
            help_text = subprocess.check_output(command, text=True).lower()
            self.assertNotIn("--systematic", help_text)
            self.assertNotIn("--variation", help_text)
            self.assertNotIn("--dataset", help_text)

    def test_local_includes_resolve(self):
        sources = list((ROOT / "pipeline").rglob("*.cpp"))
        sources += list((ROOT / "pipeline").rglob("*.hpp"))
        sources += list((ROOT / "pipeline").rglob("*.C"))
        for source in sources:
            for include in re.findall(r'^#include\s+"([^"]+)"',
                                      source.read_text(encoding="utf-8"), re.MULTILINE):
                if include.startswith("Pythia8/") or include.endswith(".h"):
                    continue
                candidates = [source.parent / include,
                              ROOT / "pipeline/generate" / include]
                self.assertTrue(any(path.resolve().is_file() for path in candidates),
                                "{} -> {}".format(source, include))

    def test_portable_inputs_and_sources(self):
        # Protect checkout portability without freezing every recipe and module name.
        paths = self.tracked_and_new_paths()
        for path in paths:
            if path.startswith(("config/", "pipeline/", "provenance/")):
                self.assertFalse((ROOT / path).is_symlink(), path)
            if path.startswith("config/"):
                self.assertTrue(path.endswith((".json", ".example.conf", ".cmnd")), path)
            if path.startswith("pipeline/"):
                self.assertTrue(path.endswith((".py", ".cpp", ".hpp", ".json", ".patch")), path)
        self.assertIn("provenance/current.json", paths)


if __name__ == "__main__":
    unittest.main()
