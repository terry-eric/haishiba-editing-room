import tempfile
import unittest
from pathlib import Path

import numpy as np

import master_grade


class MasterGradeTests(unittest.TestCase):
    def filter_for(self, grade, folder):
        graph = []
        label = master_grade.filter_nodes(grade, graph, 'picture', folder, None, {})
        return label, graph

    def test_old_project_and_identity_curves_preserve_picture(self):
        with tempfile.TemporaryDirectory() as folder:
            for grade in ({}, {'curves': {'R': [[0, 0], [1, 1]]}}):
                self.assertEqual(self.filter_for(grade, folder), ('picture', []))
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_master_curve_precedes_individual_channels(self):
        curves = {'L': [[0, 1], [1, 0]], 'B': [[0, 0], [1, .5]]}
        with tempfile.TemporaryDirectory() as folder:
            label, graph = self.filter_for({'curves': curves}, folder)
            self.assertEqual(label, 'mastercurves')
            self.assertIn('[picture]lut1d=', graph[0])
            values = np.loadtxt(Path(folder) / 'master-curves.cube', skiprows=1)
            np.testing.assert_allclose(values[0], [1, 1, 128/255])
            np.testing.assert_allclose(values[-1], [0, 0, 0])
            np.testing.assert_allclose(values[128], [127/255, 127/255, 64/255])

    def test_invalid_curve_fails_before_export(self):
        for points in ([[0, 0], [0, .5], [1, 1]], [[.2, .2], [1, 1]]):
            with self.assertRaises(ValueError):
                master_grade.validate({'curves': {'G': points}})
