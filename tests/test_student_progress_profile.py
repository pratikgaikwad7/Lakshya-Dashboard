import datetime
import unittest
from unittest.mock import patch

from app import create_app
from config import TestingConfig
from models.user_model import User


class StudentProgressProfileTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestingConfig)
        self.client = self.app.test_client()
        self.admin = User({
            "id": 1,
            "username": "admin",
            "role": "Admin",
            "plant_location": None,
        })
        self.student = {
            "id": 7,
            "email": "trainee@example.com",
            "employee_name": "Asha Patil",
            "ticket_no": "T-007",
            "diploma_branch": "Mechanical",
            "gender": "Female",
            "mobile_no": "9999999999",
            "department": "Manufacturing",
            "bc_no": "BC-7",
            "reporting_manager": "R. Manager",
            "function": "Production",
            "plant_location": "Pune_CV",
            "batch_year": 2025,
            "batch_no": 3,
            "status": "active",
            "bits_stream": "Manufacturing Systems",
            "date_of_joining": datetime.date(2025, 7, 1),
            "end_date": datetime.date(2029, 6, 30),
        }

    def authenticated_get(self, history, user=None, placements=None):
        user = user or self.admin
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user.id)
            session["_fresh"] = True

        with (
            patch("models.user_model.get_user_by_id", return_value=user),
            patch("routes.evaluations.get_student_by_id", return_value=self.student),
            patch("routes.evaluations.get_placements", return_value=placements or {}),
            patch("routes.evaluations.get_year_one_training", return_value=None),
            patch("routes.evaluations.get_placement_options", return_value={}),
            patch(
                "routes.evaluations.get_student_evaluation_history",
                return_value=history,
            ),
        ):
            return self.client.get("/evaluations/7/profile")

    def test_authenticated_non_evaluator_can_view_profile_but_not_evaluation_sheet(self):
        viewer = User({
            "id": 2,
            "username": "viewer",
            "role": "HR Head",
            "plant_location": "Pune_CV",
        })
        history = [{
            "id": 11,
            "student_id": 7,
            "semester": 1,
            "semester_status": "completed",
            "score_attendance": 8,
            "score_suggestions": 7,
            "score_projects": 9,
            "score_recognitions": 8,
            "score_safety": 9,
            "score_discipline": 8,
            "score_bits_attendance": 7,
            "score_equipment": 8,
            "score_shop_task": 9,
            "score_function_output": 7,
            "training_marks": 82,
            "bits_cgpa": 8.4,
            "updated_at": datetime.datetime(2026, 7, 1, 9, 30),
        }]

        profile_response = self.authenticated_get(history, viewer)
        profile_html = profile_response.get_data(as_text=True)
        self.assertEqual(profile_response.status_code, 200)
        self.assertIn("Asha Patil", profile_html)
        self.assertIn("Read-only semester record", profile_html)
        self.assertIn("Not Recorded", profile_html)
        self.assertNotIn("Add rotation", profile_html)
        self.assertIn("R. Manager", profile_html)
        self.assertNotIn("Open evaluation", profile_html)
        self.assertNotIn("View evaluation sheet", profile_html)

        with patch("models.user_model.get_user_by_id", return_value=viewer):
            sheet_response = self.client.get("/evaluations/7?semester=1")
        self.assertEqual(sheet_response.status_code, 403)

    def test_profile_renders_semester_history_and_weighted_scores(self):
        response = self.authenticated_get([
            {
                "id": 11,
                "student_id": 7,
                "semester": 1,
                "semester_status": "completed",
                "score_attendance": 8,
                "score_suggestions": 7,
                "score_projects": 9,
                "score_recognitions": 8,
                "score_safety": 9,
                "score_discipline": 8,
                "score_bits_attendance": 7,
                "score_equipment": 8,
                "score_shop_task": 9,
                "score_function_output": 7,
                "training_marks": 82,
                "bits_cgpa": 8.4,
                "calc_training_total": 16.4,
                "calc_ojt_total": 40,
                "calc_bits_total": 25.2,
                "calc_grand_total": 81.6,
                "updated_at": datetime.datetime(2026, 7, 1, 9, 30),
            },
            {
                "id": 12,
                "student_id": 7,
                "semester": 2,
                "semester_status": "ongoing",
                "score_attendance": 0,
                "score_suggestions": 0,
                "score_projects": 0,
                "score_recognitions": 0,
                "score_safety": 0,
                "score_discipline": 0,
                "score_bits_attendance": 0,
                "score_equipment": 0,
                "score_shop_task": 0,
                "score_function_output": 0,
                "training_marks": 0,
                "bits_cgpa": 0,
                "calc_training_total": 0,
                "calc_ojt_total": 0,
                "calc_bits_total": 0,
                "calc_grand_total": 0,
                "updated_at": datetime.datetime(2026, 7, 20, 11, 0),
            },
        ])

        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Asha Patil", html)
        self.assertIn("Complete performance record", html)
        self.assertIn("Semester 1", html)
        self.assertIn("Semester 2", html)
        self.assertIn("81.6", html)
        self.assertIn("View evaluation sheet", html)
        self.assertIn('data-semester-target="semester-2"', html)
        self.assertIn("student-progress-profile.js", html)
        self.assertEqual(html.count('<dialog id="rotationDialog"'), 1)
        self.assertEqual(html.count('data-placement-form'), 1)

    def test_all_seven_semesters_render_only_their_own_placements(self):
        history = [
            {"semester": number, "semester_status": "completed"}
            for number in range(1, 8)
        ]
        placements = {
            number: {
                "id": number, "revision": 1,
                "department": f"Rotation department {number}",
                "start_date": datetime.date(2025, number, 1),
                "end_date": None, "days": None,
                "skills": [f"Skill {number}"], "achievements": [f"Achievement {number}"],
            }
            for number in range(1, 8)
        }
        response = self.authenticated_get(history, placements=placements)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for number in range(1, 8):
            panel = html.split(f'id="semester-{number}"', 1)[1].split("</article>", 1)[0]
            self.assertIn(f"Rotation department {number}", panel)
            self.assertIn(f"Skill {number}", panel)
            self.assertIn(f"Achievement {number}", panel)
            self.assertEqual(panel.count("Rotation department "), 2)
            self.assertLess(panel.index("semester-card__overview"), panel.index("Semester Rotation Profile"))
            self.assertLess(panel.index("Semester Rotation Profile"), panel.index("Competency breakdown"))

    def test_missing_placements_use_master_then_latest_saved_semester(self):
        history = [
            {"semester": number, "semester_status": "completed"}
            for number in range(1, 4)
        ]
        saved = {2: {
            "id": 42, "revision": 1, "reporting_manager": "New manager",
            "start_date": datetime.date(2025, 7, 1), "end_date": None, "days": None,
            "skills": ["Welding"], "achievements": ["Built fixture"],
        }}
        html = self.authenticated_get(history, placements=saved).get_data(as_text=True)
        panels = [html.split(f'id="semester-{n}"', 1)[1].split("</article>", 1)[0]
                  for n in range(1, 4)]
        self.assertIn("R. Manager", panels[0])
        self.assertNotIn("New manager", panels[0])
        self.assertIn("New manager", panels[1])
        self.assertIn("New manager", panels[2])
        self.assertIn("Welding", panels[1])
        self.assertIn("Built fixture", panels[1])
        self.assertNotIn("Welding", panels[2])
        self.assertNotIn("Built fixture", panels[2])
        self.assertNotIn("2025-07-01", panels[2])
        for panel in panels:
            self.assertEqual(panel.count("Edit Rotation"), 1)
            self.assertNotIn("Add rotation", panel)

    def test_placement_post_uses_student_semester_and_rotation_id(self):
        self.authenticated_get([])
        with (
            patch("models.user_model.get_user_by_id", return_value=self.admin),
            patch("routes.evaluations.get_student_by_id", return_value=self.student),
            patch("routes.evaluations.save_placement") as save,
        ):
            response = self.client.post("/evaluations/7/profile/placement/2/42", data={
                "start_date": "2025-07-01", "revision": "3",
                "skills": "Welding\n Inspection \nWelding", "achievements": "Built fixture",
            })
            self.assertEqual(response.status_code, 303)
            self.assertTrue(response.location.endswith("/profile#semester-2"))
            student, semester, values, rotation, revision = save.call_args.args
            self.assertEqual((student, semester, rotation, revision), (7, 2, 42, 3))
            self.assertEqual(values["skills"], ["Welding", "Inspection"])
            self.assertEqual(values["achievements"], ["Built fixture"])
            self.assertIsNone(values["end_date"])

            save.reset_mock()
            response = self.client.post("/evaluations/7/profile/placement/2", data={
                "start_date": "2025-07-02", "end_date": "2025-07-01",
            })
            self.assertEqual(response.status_code, 400)
            save.assert_not_called()
            response = self.client.post(
                "/evaluations/7/profile/placement/2",
                data={"end_date": "2025-07-01"},
                headers={"Accept": "application/json"},
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("start date", response.json["error"])
            save.assert_not_called()

    def test_placement_post_requires_edit_role_and_plant_access(self):
        for role, plant in [("HR Head", "Pune_CV"), ("SDC Coordinator", "Dharwad_CV")]:
            user = User({"id": 2, "username": "viewer", "role": role, "plant_location": plant})
            with self.subTest(role=role):
                self.authenticated_get([], user)
                with (
                    patch("models.user_model.get_user_by_id", return_value=user),
                    patch("routes.evaluations.get_student_by_id", return_value=self.student),
                    patch("routes.evaluations.save_placement") as save,
                ):
                    response = self.client.post("/evaluations/7/profile/placement/1", data={
                        "start_date": "2025-07-01",
                    })
                self.assertEqual(response.status_code, 403)
                save.assert_not_called()

    def test_profile_handles_student_without_semester_records(self):
        response = self.authenticated_get([])

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "No semester records have been created for this trainee.",
            response.get_data(as_text=True),
        )


if __name__ == "__main__":
    unittest.main()
