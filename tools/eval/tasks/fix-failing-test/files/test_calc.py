import unittest

import calc


class CalcTest(unittest.TestCase):
    def test_average(self):
        self.assertEqual(calc.average([2, 4, 6]), 4.0)
        self.assertEqual(calc.average([5]), 5.0)

    def test_empty(self):
        self.assertEqual(calc.average([]), 0)


if __name__ == "__main__":
    unittest.main()
