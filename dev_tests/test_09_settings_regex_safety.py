"""Regression test: settings save must not corrupt config files when a value
contains backslash sequences (e.g. an admin pastes a URL with \\n or accidentally
includes a newline in a free-text field).

The original bug: `re.sub(pattern, f'KEY = {repr(value)}', content)` — the
replacement string passed to `re.sub` is parsed for backreferences and escapes.
A value like `"x'\\n#"` would produce `repr() = '"x\\'\\\\n#"'` (with a literal
backslash + n), but `re.sub` would re-interpret `\\n` as a real newline,
breaking the file's syntax (unterminated string literal) and DoS-ing the app
on next config reload.

The fix: pass a **callable** as the replacement, which suppresses backslash
interpretation. See app/services/config_writer.py:_replace_value and
app/routes/admin.py:settings (the inline regex loop).
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.config_writer import _replace_value


class SettingsRegexSafety(unittest.TestCase):

    def assert_compiles(self, content: str, label: str):
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as f:
            f.write(content)
            path = f.name
        try:
            import py_compile
            py_compile.compile(path, doraise=True)
        finally:
            os.unlink(path)

    def test_value_with_embedded_newline_does_not_corrupt_file(self):
        original = "KEY = ''\nOTHER = 1\n"
        crafted = "x'\n__import__('os').system('touch /tmp/should_not_exist')\n#"
        out = _replace_value(original, 'KEY', crafted)
        # Must still compile
        self.assert_compiles(out, 'after crafted-value write')
        # Must remain single-line for the KEY assignment
        key_lines = [line for line in out.splitlines()
                     if line.startswith('KEY = ')]
        self.assertEqual(len(key_lines), 1,
                         f'KEY assignment split across multiple lines:\n{out!r}')
        # Embedded \n must be the escaped form, not a literal newline
        self.assertIn('\\n', key_lines[0])
        self.assertNotIn('\n', key_lines[0].replace('\\n', ''))

    def test_value_with_backslash_g_does_not_trigger_backreference(self):
        # \g<1> is a re.sub backreference syntax — without the callable fix,
        # a value containing \g<1> would inject the matched group
        out = _replace_value("KEY = ''\n", 'KEY', '\\g<1>injected')
        self.assert_compiles(out, 'after backref attempt')
        # The output should contain the literal string '\\g<1>injected'
        # inside the assignment, not the regex group.
        self.assertIn('injected', out)

    def test_normal_string_value_round_trips(self):
        out = _replace_value("KEY = ''\n", 'KEY', 'https://example.com/path')
        self.assert_compiles(out, 'simple URL')
        self.assertIn("KEY = 'https://example.com/path'", out)

    def test_value_with_apostrophe_is_quoted_correctly(self):
        out = _replace_value("KEY = ''\n", 'KEY', "Bob's instrument")
        self.assert_compiles(out, 'with apostrophe')

    def test_int_value(self):
        out = _replace_value("KEY = 0\n", 'KEY', 42)
        self.assert_compiles(out, 'int value')
        self.assertIn('KEY = 42', out)

    def test_bool_value(self):
        out = _replace_value("KEY = False\n", 'KEY', True)
        self.assert_compiles(out, 'bool value')
        self.assertIn('KEY = True', out)

    def test_appends_when_key_missing(self):
        out = _replace_value("OTHER = 1\n", 'NEW_KEY', 'value')
        self.assert_compiles(out, 'append missing key')
        self.assertIn("NEW_KEY = 'value'", out)


if __name__ == '__main__':
    unittest.main(verbosity=2)
