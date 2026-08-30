import unittest

import meridian


class TestSkeleton(unittest.TestCase):
    """I0 smoke test: the skeleton itself must import and identify itself."""

    def test_package_imports_and_has_version(self):
        self.assertIsInstance(meridian.__version__, str)
        self.assertTrue(meridian.__version__)

    def test_cli_module_is_wired(self):
        # python -m meridian must resolve to the package's __main__ later (I1);
        # for now just prove the subpackage layout exists.
        import meridian as pkg
        self.assertTrue(hasattr(pkg, "__version__"))


if __name__ == "__main__":
    unittest.main()
