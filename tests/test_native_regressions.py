"""Compile native regression probes against the production Swift source on macOS."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "Requires macOS and Swift")
class NativeRegressionTests(unittest.TestCase):
    def test_startup_and_polling(self):
        root = Path(__file__).resolve().parents[1]
        sources = root / "Sources" / "x2notion"
        with tempfile.TemporaryDirectory(prefix="x2notion-native-tests-") as directory:
            folder = Path(directory)
            # Keep extensions in the same source file so they can exercise private
            # methods without exposing test-only APIs in the application.
            source = "\n".join((sources / name).read_text() for name in [
                "BackendProcessManager.swift", "ContentViewModel.swift",
                "Models.swift", "PolicyTemplate.swift", "ImportSettings.swift",
                "ImportBackend.swift", "ImportCommand.swift",
            ])
            # The probe never reads or writes the user's credentials.
            source += '''\n enum KeychainStore {
                static func get(_ account: String, reportAccessError: Bool) throws -> String { "" }
                static func set(_ value: String, for account: String) throws {}
            }\n'''
            source += (root / "tests" / "native_regressions.swift").read_text()
            (folder / "Probe.swift").write_text(source)
            compiled = subprocess.run([
                "swiftc", "-swift-version", "6", "-parse-as-library", "-module-cache-path",
                str(folder / "module-cache"), str(folder / "Probe.swift"), "-o", str(folder / "probe"),
            ], text=True, capture_output=True, timeout=90)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            result = subprocess.run([str(folder / "probe")], cwd=root,
                                    text=True, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Native regression checks passed", result.stdout)
