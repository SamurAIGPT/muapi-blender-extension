import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "muapi_command.py"
SPEC = importlib.util.spec_from_file_location("muapi_command_test", SCRIPT)
CLI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLI)


class CommandLineTests(unittest.TestCase):
    def test_generation_requires_explicit_approval_and_spending_cap(self):
        args = CLI.arguments(["--command", "generate", "--confirm", "APPROVE", "--max-cost", "0.50"])
        self.assertEqual(args.confirm, "APPROVE")
        self.assertEqual(args.max_cost, 0.5)

    def test_commands_and_lanes_are_validated(self):
        args = CLI.arguments(["--command", "models", "--lane", "IMAGE"])
        self.assertEqual((args.command, args.lane), ("models", "IMAGE"))
        with self.assertRaises(SystemExit):
            CLI.arguments(["--command", "unsafe-shell"])

    def test_recipe_command_accepts_approval_cap_and_file(self):
        args = CLI.arguments(["--command", "run-recipe", "--recipe", "workflow.json",
                              "--confirm", "APPROVE", "--max-cost", "4.25"])
        self.assertEqual((args.command, args.recipe, args.max_cost), ("run-recipe", "workflow.json", 4.25))


if __name__ == "__main__":
    unittest.main()
