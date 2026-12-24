import unittest

from core.recipes import resolve_references, validate_recipe


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.recipe = {"version": 1, "name": "Concept to asset", "max_cost_usd": 3.0, "steps": [
            {"id": "concept", "model": "image-model", "parameters": {"prompt": "chair"}},
            {"id": "mesh", "model": "mesh-model", "parameters": {
                "image_url": {"from_step": "concept", "file_key": "outputs.0"}}},
        ]}

    def test_validates_and_resolves_only_prior_step_files(self):
        recipe = validate_recipe(self.recipe)
        resolved = resolve_references(recipe["steps"][1]["parameters"], {
            "concept": {"outputs.0": "C:/muapi/result.png"}})
        self.assertEqual(resolved["image_url"], "C:/muapi/result.png")

    def test_rejects_forward_reference_and_cycles(self):
        self.recipe["steps"][0]["parameters"] = {"image": {"from_step": "mesh", "file_key": "outputs.0"}}
        with self.assertRaisesRegex(ValueError, "earlier step"):
            validate_recipe(self.recipe)

    def test_rejects_duplicate_ids_and_unbounded_workflow(self):
        self.recipe["steps"][1]["id"] = "concept"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            validate_recipe(self.recipe)
        self.recipe["steps"] = [{"id": f"step{i}", "model": "m", "parameters": {}} for i in range(21)]
        with self.assertRaisesRegex(ValueError, "between 1 and 20"):
            validate_recipe(self.recipe)


if __name__ == "__main__":
    unittest.main()
