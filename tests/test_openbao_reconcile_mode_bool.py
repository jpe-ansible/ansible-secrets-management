"""A reconcile-mode gate handed a string must still gate as a boolean.

`openbao_reconcile_mode` arrives from outside the role as often as not: a
value given on the command line as `-e openbao_reconcile_mode=true` is the
string "true", and extra-vars carry strings the same way. A `when` that ends
in a string stops the run with "Conditional result (True) was derived from
value of type 'str'", and inside `not (...)` the string "false" counts as
true, silently inverting the gate. Every use of
`openbao_reconcile_mode | default(false)` in the role must therefore be
followed by `| bool` -- whether it stands alone as a `when`, or sits inside
brackets in a larger expression.
"""

from pathlib import Path
import re
import unittest

ROLE = Path(__file__).resolve().parents[1] / "roles" / "openbao"

USE = re.compile(r"openbao_reconcile_mode\s*\|\s*default\(false\)")
BOOL_FILTER = re.compile(r"\s*\|\s*bool\b")


class ReconcileModeUsesAreBoolified(unittest.TestCase):
    def test_every_use_of_default_false_is_followed_by_bool(self):
        uses = 0
        offenders = []
        for path in sorted([*ROLE.rglob("*.yml"), *ROLE.rglob("*.yaml")]):
            text = path.read_text(encoding="utf-8")
            for match in USE.finditer(text):
                uses += 1
                if not BOOL_FILTER.match(text, match.end()):
                    line = text.count("\n", 0, match.start()) + 1
                    offenders.append(f"{path.relative_to(ROLE)}:{line}")
        self.assertGreater(uses, 0, "no openbao_reconcile_mode use was found to check")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
