import unittest

from bpmn2mcrl2.main import generate_mcrl2, parse_input


class Mcrl2GenerationTests(unittest.TestCase):
    def test_participant_qualified_message_flow_is_parsed(self):
        message_flows, process_trees = parse_input(
            "Message Flow from Send@Sender to Receive@Receiver\n"
            "RPST for Sender: Send\n"
            "RPST for Receiver: Receive\n"
        )
        self.assertEqual(message_flows, [("Send", "Receive", "Sender", "Receiver")])
        self.assertEqual(process_trees, [("Sender", "Send"), ("Receiver", "Receive")])

    def test_message_endpoints_are_visible_only_after_communication(self):
        specification = generate_mcrl2(
            "Message Flow from Send@Sender to Receive@Receiver\n"
            "RPST for Sender: Send\n"
            "RPST for Receiver: Receive\n"
        )
        self.assertIn(
            "local_Sender_Send | i_Sender_Send_Receiver_Receive -> Send",
            specification,
        )
        self.assertIn(
            "o_Sender_Send_Receiver_Receive | local_Receiver_Receive -> Receive",
            specification,
        )
        self.assertIn("allow(\n\t\t{Send, Receive}", specification)
        self.assertNotIn("{local_Sender_Send", specification.split("allow(", 1)[1].split("}", 1)[0])

    def test_same_activity_label_on_two_participants_has_distinct_local_actions(self):
        specification = generate_mcrl2(
            "Message Flow from Handle@Sender to Handle@Receiver\n"
            "RPST for Sender: Handle\n"
            "RPST for Receiver: Handle\n"
        )
        self.assertIn(
            "local_Sender_Handle | i_Sender_Handle_Receiver_Handle -> Handle",
            specification,
        )
        self.assertIn(
            "o_Sender_Handle_Receiver_Handle | local_Receiver_Handle -> Handle",
            specification,
        )

    def test_parallel_tree_uses_symbolic_marking_instead_of_interleaving_expansion(self):
        specification = generate_mcrl2(
            "RPST for P: |(.(A,B,C),.(D,E,F),.(G,H,I))\n"
        )
        self.assertIn("s0,s1", specification)
        self.assertIn(": Bool", specification)
        self.assertNotIn(" || ", specification)
        self.assertLess(len(specification), 1_500)


if __name__ == "__main__":
    unittest.main()
