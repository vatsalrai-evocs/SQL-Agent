import unittest

from graph.enterprise_nodes import (
    ambiguity_detection_node,
    analytics_planning_node,
    business_concept_mapping_node,
    deterministic_schema_selection_node,
    intent_classification_node,
    join_planner_node,
    relationship_discovery_node,
    schema_grounding_node,
    sql_blueprint_node,
    sql_validation_node,
)


HRMS_CATALOG = {
    "hrms_db": {
        "database": "hrms_db",
        "tables": {
            "public.departments": {
                "schema": "public",
                "name": "departments",
                "type": "table",
                "columns": [
                    {"name": "department_id", "type": "INTEGER", "primary_key": True},
                    {"name": "department_name", "type": "VARCHAR"},
                ],
                "foreign_keys": [],
            },
            "public.employees": {
                "schema": "public",
                "name": "employees",
                "type": "table",
                "columns": [
                    {"name": "employee_id", "type": "INTEGER", "primary_key": True},
                    {"name": "first_name", "type": "VARCHAR"},
                    {"name": "last_name", "type": "VARCHAR"},
                    {"name": "salary", "type": "NUMERIC"},
                    {"name": "department_id", "type": "INTEGER"},
                    {"name": "designation_id", "type": "INTEGER"},
                    {"name": "location_id", "type": "INTEGER"},
                ],
                "foreign_keys": [
                    {
                        "columns": ["department_id"],
                        "referred_table": "public.departments",
                        "referred_columns": ["department_id"],
                    },
                    {
                        "columns": ["designation_id"],
                        "referred_table": "public.designations",
                        "referred_columns": ["designation_id"],
                    },
                    {
                        "columns": ["location_id"],
                        "referred_table": "public.locations",
                        "referred_columns": ["location_id"],
                    },
                ],
            },
            "public.designations": {
                "schema": "public",
                "name": "designations",
                "type": "table",
                "columns": [
                    {"name": "designation_id", "type": "INTEGER", "primary_key": True},
                    {"name": "title", "type": "VARCHAR"},
                    {"name": "grade", "type": "VARCHAR"},
                ],
                "foreign_keys": [],
            },
            "public.locations": {
                "schema": "public",
                "name": "locations",
                "type": "table",
                "columns": [
                    {"name": "location_id", "type": "INTEGER", "primary_key": True},
                    {"name": "city", "type": "VARCHAR"},
                    {"name": "state", "type": "VARCHAR"},
                    {"name": "country", "type": "VARCHAR"},
                ],
                "foreign_keys": [],
            },
            "public.employee_projects": {
                "schema": "public",
                "name": "employee_projects",
                "type": "table",
                "columns": [
                    {"name": "employee_id", "type": "INTEGER", "primary_key": True},
                    {"name": "project_id", "type": "INTEGER", "primary_key": True},
                ],
                "foreign_keys": [
                    {
                        "columns": ["employee_id"],
                        "referred_table": "public.employees",
                        "referred_columns": ["employee_id"],
                    },
                    {
                        "columns": ["project_id"],
                        "referred_table": "public.projects",
                        "referred_columns": ["project_id"],
                    },
                ],
            },
            "public.projects": {
                "schema": "public",
                "name": "projects",
                "type": "table",
                "columns": [
                    {"name": "project_id", "type": "INTEGER", "primary_key": True},
                    {"name": "project_name", "type": "VARCHAR"},
                    {"name": "end_date", "type": "DATE"},
                ],
                "foreign_keys": [],
            },
            "public.attendance": {
                "schema": "public",
                "name": "attendance",
                "type": "table",
                "columns": [
                    {"name": "attendance_id", "type": "INTEGER", "primary_key": True},
                    {"name": "employee_id", "type": "INTEGER"},
                    {"name": "attendance_date", "type": "DATE"},
                ],
                "foreign_keys": [
                    {
                        "columns": ["employee_id"],
                        "referred_table": "public.employees",
                        "referred_columns": ["employee_id"],
                    }
                ],
            },
            "public.leaves": {
                "schema": "public",
                "name": "leaves",
                "type": "table",
                "columns": [
                    {"name": "leave_id", "type": "INTEGER", "primary_key": True},
                    {"name": "employee_id", "type": "INTEGER"},
                ],
                "foreign_keys": [
                    {
                        "columns": ["employee_id"],
                        "referred_table": "public.employees",
                        "referred_columns": ["employee_id"],
                    }
                ],
            },
            "public.performance_reviews": {
                "schema": "public",
                "name": "performance_reviews",
                "type": "table",
                "columns": [
                    {"name": "review_id", "type": "INTEGER", "primary_key": True},
                    {"name": "employee_id", "type": "INTEGER"},
                    {"name": "rating", "type": "NUMERIC"},
                ],
                "foreign_keys": [
                    {
                        "columns": ["employee_id"],
                        "referred_table": "public.employees",
                        "referred_columns": ["employee_id"],
                    }
                ],
            },
        },
    }
}


class EnterpriseGuardrailTests(unittest.TestCase):
    def test_greeting_does_not_require_sql(self):
        result = intent_classification_node({"question": "Hi"})

        self.assertEqual(result["intent"], "greeting")
        self.assertFalse(result["requires_sql"])
        self.assertIn("Hi", result["answer"])

    def test_business_concepts_map_to_real_schema_objects(self):
        result = business_concept_mapping_node(
            {
                "question": "Show project workload by employee",
                "schemas": HRMS_CATALOG,
            }
        )

        mapping = result["concept_mapping"]
        self.assertIn("public.employee_projects", mapping["tables"])
        self.assertNotIn("public.project_workload", mapping["tables"])

    def test_department_summary_builds_analytics_plan(self):
        state = {
            "question": (
                "Provide a department-wise summary showing total employees, "
                "average salary, average performance rating, total leaves taken, "
                "and active project count."
            ),
            "schemas": HRMS_CATALOG,
        }
        state.update(business_concept_mapping_node(state))
        result = analytics_planning_node(state)

        metric_names = {metric["name"] for metric in result["analytics_plan"]["metrics"]}
        self.assertIn("employee_count", metric_names)
        self.assertIn("average_salary", metric_names)
        self.assertIn("average_rating", metric_names)
        self.assertIn("leave_count", metric_names)
        self.assertIn("project_count", metric_names)
        self.assertIn("public.departments.department_name", result["analytics_plan"]["group_by"])

    def test_risk_question_requests_clarification(self):
        state = {
            "question": (
                "Which department appears to be at the highest risk based on "
                "employee performance, attendance, leave utilization, and project workload?"
            ),
            "schemas": HRMS_CATALOG,
            "requires_sql": True,
        }
        state.update(business_concept_mapping_node(state))
        state.update(analytics_planning_node(state))

        result = ambiguity_detection_node(state)

        self.assertTrue(result["ambiguity_detected"])
        self.assertTrue(result["requires_clarification"])
        self.assertIn("Would you like me to proceed", result["answer"])

    def test_schema_grounding_drops_hallucinated_tables_and_columns(self):
        result = schema_grounding_node(
            {
                "schemas": HRMS_CATALOG,
                "selected_database": "hrms_db",
                "relevant_tables": ["public.employees", "public.employee_attendance"],
                "relevant_columns": {
                    "public.employees": ["employee_id", "fake_column"],
                    "public.employee_attendance": ["id"],
                },
                "ambiguity_detected": False,
            }
        )

        self.assertEqual(result["approved_tables"], ["public.employees"])
        self.assertEqual(result["approved_columns"]["public.employees"], ["employee_id"])
        self.assertIn("Dropped hallucinated tables", " ".join(result["grounding_errors"]))

    def test_sql_validation_rejects_unapproved_tables_before_execution(self):
        result = sql_validation_node(
            {
                "sql_query": "SELECT * FROM public.employee_attendance",
                "approved_tables": ["public.employees"],
                "selected_database": "hrms_db",
                "grounding_confidence": 1.0,
                "ambiguity_detected": False,
            }
        )

        self.assertIn("outside the selected schema", result["error"])

    def test_join_planner_uses_fk_path_for_employee_department_project_query(self):
        state = {
            "question": "Show top 10 employees with department name and project count.",
            "schemas": HRMS_CATALOG,
            "schema": "",
        }
        state.update(relationship_discovery_node(state))
        state.update(business_concept_mapping_node(state))
        state.update(analytics_planning_node(state))
        state.update(sql_blueprint_node(state))
        state.update(deterministic_schema_selection_node(state))
        result = join_planner_node(state)

        predicates = {join["predicate"] for join in result["join_plan"]["joins"]}
        self.assertIn("e.department_id = d.department_id", predicates)
        self.assertIn("ep.employee_id = e.employee_id", predicates)
        self.assertNotIn("d.department_name = e.department_id", predicates)

    def test_sql_validation_rejects_invalid_join_predicate(self):
        result = sql_validation_node(
            {
                "sql_query": (
                    "SELECT d.department_name "
                    "FROM public.employees e "
                    "JOIN public.departments d ON d.department_name = e.department_id"
                ),
                "approved_tables": ["public.employees", "public.departments"],
                "approved_columns": {
                    "public.employees": ["employee_id", "department_id"],
                    "public.departments": ["department_id", "department_name"],
                },
                "join_plan": {
                    "joins": [
                        {
                            "from_table": "public.employees",
                            "from_column": "department_id",
                            "to_table": "public.departments",
                            "to_column": "department_id",
                        }
                    ]
                },
                "selected_database": "hrms_db",
                "grounding_confidence": 1.0,
                "ambiguity_detected": False,
            }
        )

        self.assertIn("not in the FK join plan", result["error"])


if __name__ == "__main__":
    unittest.main()
