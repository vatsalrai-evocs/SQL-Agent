import unittest

from graph.workflow import graph


class WorkflowIntegrationTests(unittest.TestCase):
    def test_greeting_short_circuits_before_sql_workflow(self):
        result = graph.invoke({"question": "Hi"})

        self.assertEqual(result["intent"], "greeting")
        self.assertFalse(result["requires_sql"])
        self.assertFalse(result.get("sql_query"))
        self.assertEqual(result.get("sql_result"), {})


if __name__ == "__main__":
    unittest.main()
