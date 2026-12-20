import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from sentinelrt.cli import main
from test_metrics import report


class CliTests(unittest.TestCase):
    def test_comparison_exit_codes(self):
        with tempfile.TemporaryDirectory() as temp:
            baseline = Path(temp) / "baseline.json"
            candidate = Path(temp) / "candidate.json"
            baseline.write_text(json.dumps(report()))
            for scale, code in ((1, 0), (1.5, 1)):
                candidate.write_text(json.dumps(report(scale)))
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["compare", str(baseline), str(candidate)]), code)
            candidate.write_text("{}")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["compare", str(baseline), str(candidate)]), 2)
