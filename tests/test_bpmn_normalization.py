import tempfile
import unittest
from pathlib import Path

from bpmn2mcrl2.main import _sanitize_name, generate_mcrl2, parse_bpmn
from scripts.benchmark_verification_scale import extract_collaboration_behavior


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class BpmnNormalizationTests(unittest.TestCase):
    def test_unbound_constraint_namespace_is_repaired(self):
        case = REPOSITORY_ROOT / "experiments" / "airport_pass" / "collaboration.bpmn"
        _, _, message_flows, _, _, constraints, _ = parse_bpmn(case)
        self.assertEqual(len(message_flows), 5)
        self.assertEqual(len(constraints), 2)

    def test_message_start_event_remains_an_observable_activity(self):
        case = (
            REPOSITORY_ROOT
            / "experiments"
            / "self_service_restaurant"
            / "collaboration.bpmn"
        )
        with tempfile.TemporaryDirectory(prefix="bpmn_event_test_") as temporary:
            behavior, _ = extract_collaboration_behavior(case, Path(temporary))
        labels = {action.label for action in behavior.action_occurrences()}
        self.assertIn("Order_received", labels)
        self.assertTrue(
            any(flow.target.label == "Order_received" for flow in behavior.message_flows)
        )

    def test_legacy_named_constraints_are_not_message_flows(self):
        case = REPOSITORY_ROOT / "experiments" / "quote_order" / "collaboration.bpmn"
        _, _, message_flows, _, _, constraints, _ = parse_bpmn(case)
        self.assertEqual(len(message_flows), 4)
        self.assertEqual(len(constraints), 3)
        self.assertTrue(all(kind == "response" for _, _, kind in constraints))

    def test_missing_message_endpoint_fails_loudly(self):
        invalid = """Message Flow from Send@P to Receive@Q
RPST for P: Other
RPST for Q: Receive
"""
        with self.assertRaisesRegex(ValueError, "endpoint disappeared"):
            generate_mcrl2(invalid)

    def test_mcrl2_reserved_activity_name_is_prefixed(self):
        self.assertEqual(_sanitize_name("delay"), "Action_delay")


if __name__ == "__main__":
    unittest.main()
