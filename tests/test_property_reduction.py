import json
import shutil
import tempfile
import unittest
from pathlib import Path

from bpmn2mcrl2.main import create_folder_and_file, generate_mcrl2
from bpmn2mcrl2.condec import formula_for_constraint
from bpmn2mcrl2.property_reduction import (
    ActionRef,
    CollaborationBehavior,
    MessageFlow,
    ReductionError,
    render_rpst_expression,
    reduce_for_property,
)
from scripts.benchmark_verification_scale import (
    extract_collaboration_behavior,
    run_command,
)
from bpmn2mcrl2.trace_semantics import (
    assert_projection_preserved,
    projected_maximal_traces,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class PropertyReductionUnitTests(unittest.TestCase):
    def test_relevant_receive_keeps_sender_but_irrelevant_receiver_is_removed(self):
        behavior = CollaborationBehavior.from_rpst(
            {
                "A": ".(Send,Confirm)",
                "B": ".(Receive,Complete)",
            },
            [
                MessageFlow(ActionRef("A", "Send"), ActionRef("B", "Receive")),
                MessageFlow(ActionRef("B", "Complete"), ActionRef("A", "Confirm")),
            ],
        )
        result = reduce_for_property(behavior, ["Receive", "Complete"])
        self.assertEqual(result.behavior.metrics().participants, 2)
        self.assertEqual(result.behavior.metrics().message_flows, 1)
        self.assertEqual(result.behavior.message_flows[0].target.label, "Receive")
        self.assertIn(ActionRef("B", "Complete"), result.localized_senders)

    def test_cross_participant_causal_corridor_is_retained(self):
        behavior = CollaborationBehavior.from_rpst(
            {
                "Coordinator": ".(Accept_001,Issue_006)",
                "Early": "Complete_001",
                "Late": "Receive_006",
            },
            [
                MessageFlow(
                    ActionRef("Early", "Complete_001"),
                    ActionRef("Coordinator", "Accept_001"),
                ),
                MessageFlow(
                    ActionRef("Coordinator", "Issue_006"),
                    ActionRef("Late", "Receive_006"),
                ),
            ],
        )
        result = reduce_for_property(behavior, ["Receive_006", "Complete_001"])
        self.assertEqual(len(result.causal_message_flows), 2)
        self.assertEqual(result.behavior.metrics().initial_processes, 5)

    def test_ambiguous_property_label_is_rejected(self):
        behavior = CollaborationBehavior.from_rpst(
            {"A": "Handle", "B": "Handle"}, []
        )
        with self.assertRaisesRegex(ReductionError, "ambiguous"):
            reduce_for_property(behavior, ["Handle"])

    def test_irrelevant_choice_branch_becomes_unobservable_empty_branch(self):
        behavior = CollaborationBehavior.from_rpst(
            {"A": "+(Relevant,Irrelevant)"}, []
        )
        result = reduce_for_property(behavior, ["Relevant"])
        self.assertEqual(
            render_rpst_expression(result.behavior.participant_trees["A"]),
            "+(Relevant,tau)",
        )

    def test_duplicate_activity_occurrence_is_rejected(self):
        with self.assertRaisesRegex(ReductionError, "unique"):
            CollaborationBehavior.from_rpst({"A": ".(Repeat,Repeat)"}, [])

    def test_all_xor_message_alternatives_are_retained(self):
        """Regression for the unsound minimum-message-path heuristic."""
        behavior = CollaborationBehavior.from_rpst(
            {
                "P": ".(A,|(S1,S2))",
                "Q": ".(+(R1,R2),B)",
            },
            [
                MessageFlow(ActionRef("P", "S1"), ActionRef("Q", "R1")),
                MessageFlow(ActionRef("P", "S2"), ActionRef("Q", "R2")),
            ],
        )
        result = reduce_for_property(behavior, ["A", "B"])

        self.assertEqual(result.behavior.metrics().message_flows, 2)
        assert_projection_preserved(behavior, result.behavior, ["A", "B"])
        self.assertEqual(
            projected_maximal_traces(result.behavior, ["A", "B"]),
            frozenset({("A", "B")}),
        )

    def test_maximal_trace_projection_is_preserved_across_rules_r1_to_r4(self):
        examples = [
            CollaborationBehavior.from_rpst(
                {"P": ".(Noise,A,Noise2,B,Noise3)"}, []
            ),
            CollaborationBehavior.from_rpst(
                {"P": ".(+(Noise,tau),A,|(B,Noise2))"}, []
            ),
            CollaborationBehavior.from_rpst(
                {"P": ".(A,Send)", "Q": ".(Receive,B)"},
                [MessageFlow(ActionRef("P", "Send"), ActionRef("Q", "Receive"))],
            ),
            CollaborationBehavior.from_rpst(
                {"P": ".(+(Send,tau),A)", "Q": ".(Receive,B)"},
                [MessageFlow(ActionRef("P", "Send"), ActionRef("Q", "Receive"))],
            ),
        ]
        for behavior in examples:
            with self.subTest(behavior=behavior.input_text()):
                reduced = reduce_for_property(behavior, ["A", "B"])
                assert_projection_preserved(behavior, reduced.behavior, ["A", "B"])


@unittest.skipUnless(
    all(shutil.which(tool) for tool in ("mcrl22lps", "lps2pbes", "pbes2bool")),
    "mCRL2 command-line tools are not installed",
)
class PropertyReductionIntegrationTests(unittest.TestCase):
    def _check(
        self,
        lps_path: Path,
        constraint_type: str,
        source: str,
        target: str,
        work_dir: Path,
    ) -> bool:
        formula_path = work_dir / f"{source}_{target}.mcf"
        pbes_path = work_dir / f"{source}_{target}.pbes"
        formula_path.write_text(
            formula_for_constraint(constraint_type, source, target), encoding="utf-8"
        )
        run_command(
            ["lps2pbes", "-c", str(lps_path), "-f", str(formula_path), str(pbes_path)]
        )
        return run_command(["pbes2bool", str(pbes_path)]).stdout.strip().lower() == "true"

    def test_full_and_reduced_models_agree_on_all_scale_01_constraints(self):
        case_dir = REPOSITORY_ROOT / "experiments" / "verification_scale" / "scale_01"
        metadata = json.loads((case_dir / "constraints.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="property_reduction_test_") as temporary:
            work_dir = Path(temporary)
            split_dir = work_dir / "split"
            split_dir.mkdir()
            behavior, _ = extract_collaboration_behavior(
                case_dir / "collaboration.bpmn", split_dir
            )

            full_dir = work_dir / "full"
            full_spec, _ = create_folder_and_file(
                full_dir, generate_mcrl2(behavior.input_text())
            )
            full_lps = full_dir / "model.lps"
            run_command(["mcrl22lps", str(full_spec), str(full_lps)])

            for index, constraint in enumerate(metadata["constraints"], 1):
                source = constraint["source"]
                target = constraint["target"]
                constraint_type = constraint["constraint_type"]
                reduced = reduce_for_property(behavior, [source, target])
                reduced_dir = work_dir / f"reduced_{index:02d}"
                reduced_spec, _ = create_folder_and_file(
                    reduced_dir, generate_mcrl2(reduced.behavior.input_text())
                )
                reduced_lps = reduced_dir / "model.lps"
                run_command(["mcrl22lps", str(reduced_spec), str(reduced_lps)])

                full_value = self._check(
                    full_lps, constraint_type, source, target, full_dir
                )
                reduced_value = self._check(
                    reduced_lps, constraint_type, source, target, reduced_dir
                )
                self.assertEqual(full_value, reduced_value, constraint["constraint_id"])
                self.assertEqual(reduced_value, constraint["expected"])


if __name__ == "__main__":
    unittest.main()
