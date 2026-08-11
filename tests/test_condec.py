import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from condec import SUPPORTED_CONSTRAINTS, formula_for_constraint, trace_satisfies


class ConDecTraceTests(unittest.TestCase):
    def test_all_five_patterns_have_positive_and_negative_traces(self):
        examples = {
            "responded_existence": (("B", "A"), ("A", "C")),
            "coexistence": (("A", "B"), ("A", "C")),
            "response": (("A", "C", "B"), ("B", "A", "C")),
            "precedence": (("A", "C", "B"), ("B", "A")),
            "succession": (("A", "C", "B"), ("B", "A", "C")),
        }
        self.assertEqual(tuple(examples), SUPPORTED_CONSTRAINTS)
        for kind, (positive, negative) in examples.items():
            with self.subTest(kind=kind, expected=True):
                self.assertTrue(trace_satisfies(kind, "A", "B", positive))
            with self.subTest(kind=kind, expected=False):
                self.assertFalse(trace_satisfies(kind, "A", "B", negative))

    def test_response_checks_every_source_occurrence(self):
        self.assertFalse(trace_satisfies("response", "A", "B", ("A", "B", "A")))


@unittest.skipUnless(
    all(shutil.which(tool) for tool in ("mcrl22lps", "lps2pbes", "pbes2bool")),
    "mCRL2 command-line tools are not installed",
)
class ConDecMcrl2Tests(unittest.TestCase):
    def _verify_expression(self, kind: str, expression: str) -> bool:
        with tempfile.TemporaryDirectory(prefix="condec_formula_test_") as temporary:
            directory = Path(temporary)
            specification = directory / "trace.mcrl2"
            lps = directory / "trace.lps"
            formula = directory / "property.mcf"
            pbes = directory / "property.pbes"
            specification.write_text(
                f"act A,B,C;\ninit {expression};\n", encoding="utf-8"
            )
            formula.write_text(
                formula_for_constraint(kind, "A", "B"), encoding="utf-8"
            )
            for command in (
                ["mcrl22lps", str(specification), str(lps)],
                ["lps2pbes", "-c", str(lps), "-f", str(formula), str(pbes)],
            ):
                completed = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(completed.returncode, 0, completed.stderr)
            completed = subprocess.run(
                ["pbes2bool", str(pbes)], capture_output=True, text=True
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return completed.stdout.strip().lower() == "true"

    def _verify(self, kind: str, trace: tuple[str, ...]) -> bool:
        return self._verify_expression(kind, ".".join(trace))

    def test_formulae_match_trace_oracle_on_positive_and_negative_examples(self):
        traces = {
            "responded_existence": (("B", "A"), ("A", "C")),
            "coexistence": (("A", "B"), ("A", "C")),
            "response": (("A", "C", "B"), ("B", "A", "C")),
            "precedence": (("A", "C", "B"), ("B", "A")),
            "succession": (("A", "C", "B"), ("B", "A", "C")),
        }
        for kind, candidates in traces.items():
            for trace in candidates:
                expected = trace_satisfies(kind, "A", "B", trace)
                with self.subTest(kind=kind, trace=trace, expected=expected):
                    self.assertEqual(self._verify(kind, trace), expected)

    def test_responded_existence_is_not_vacuous_on_an_unrelated_branch(self):
        # One maximal trace contains A without B, while another contains no A.
        # A global implication between two inevitability formulae would return
        # true here; the path-local translation correctly returns false.
        self.assertFalse(self._verify_expression("responded_existence", "A.C + C"))


if __name__ == "__main__":
    unittest.main()
