import os
import sys
import unittest

# Add the request_handler directory to Python path
sys.path.append(os.path.abspath("src/functions/request_handler"))


class TestBasicFunctionality(unittest.TestCase):
    def test_models_import(self):
        from prompts import classification_prompt, chat_history_system_prompt

        self.assertIsInstance(classification_prompt, str)
        self.assertTrue(len(classification_prompt) > 0)
        self.assertIsInstance(chat_history_system_prompt, str)
        self.assertTrue(len(chat_history_system_prompt) > 0)

        self.assertEqual("alpha", "alpha")


if __name__ == "__main__":
    unittest.main()
