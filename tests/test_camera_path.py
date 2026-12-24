import unittest

from core.camera_path import validate_camera_path


class CameraPathTests(unittest.TestCase):
    def setUp(self):
        self.recipe = {"version": 1, "frames": 48, "keyframes": [
            {"frame": 0, "location": [4, -5, 3], "target": [0, 0, 0]},
            {"frame": 24, "location": [5, 4, 3], "target": [0, 0, 0], "interpolation": "LINEAR"},
            {"frame": 47, "location": [-4, -5, 3], "target": [0, 0, 0]},
        ]}

    def test_validates_world_space_waypoints_and_defaults_to_bezier(self):
        value = validate_camera_path(self.recipe)
        self.assertEqual(value["frames"], 48)
        self.assertEqual(value["keyframes"][0]["interpolation"], "BEZIER")

    def test_rejects_incomplete_range_and_coincident_camera_target(self):
        self.recipe["keyframes"][-1]["frame"] = 46
        with self.assertRaisesRegex(ValueError, "final frame"):
            validate_camera_path(self.recipe)
        self.recipe["keyframes"][-1]["frame"] = 47
        self.recipe["keyframes"][0]["target"] = self.recipe["keyframes"][0]["location"]
        with self.assertRaisesRegex(ValueError, "differ"):
            validate_camera_path(self.recipe)

    def test_rejects_non_finite_and_duplicate_frames(self):
        self.recipe["keyframes"][1]["frame"] = 0
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            validate_camera_path(self.recipe)
        self.recipe["keyframes"][1]["frame"] = 24
        self.recipe["keyframes"][1]["location"][0] = float("nan")
        with self.assertRaisesRegex(ValueError, "finite"):
            validate_camera_path(self.recipe)


if __name__ == "__main__":
    unittest.main()
