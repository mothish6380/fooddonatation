import io
import os
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

import database
from app import app


class PortalWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = os.path.join(cls.temp_dir.name, "test.sqlite")
        database.init_db()
        app.config.update(TESTING=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def setUp(self):
        with database.get_db() as db:
            db.execute("DELETE FROM notifications")
            db.execute("DELETE FROM distributions")
            db.execute("DELETE FROM food_requests")
            db.execute("DELETE FROM food_donations")
            db.execute("DELETE FROM users")
            db.execute("DELETE FROM admins")
            db.execute("DELETE FROM contact_messages")
        database.init_db()
        self.client = app.test_client()

    def test_public_pages_and_auth_boundaries(self):
        for path in (
            "/",
            "/about",
            "/contact",
            "/food",
            "/register",
            "/login",
            "/user/login",
            "/admin/login",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

        home_page = self.client.get("/").get_data(as_text=True)
        self.assertIn("Choose your", home_page)
        self.assertIn("Continue as user", home_page)
        self.assertIn("Continue as admin", home_page)
        self.assertIn('href="/user/login">User Login</a>', home_page)
        self.assertIn('href="/admin/login">Admin Login</a>', home_page)

        login_choice = self.client.get("/login").get_data(as_text=True)
        user_login = self.client.get("/user/login").get_data(as_text=True)
        admin_login = self.client.get("/admin/login").get_data(as_text=True)
        self.assertIn("Continue as user", login_choice)
        self.assertIn('href="/user/login"', login_choice)
        self.assertIn("Continue as admin", login_choice)
        self.assertIn('href="/admin/login"', login_choice)
        self.assertIn("USER PORTAL", user_login)
        self.assertIn("Admin login", user_login)
        self.assertIn("ADMIN PORTAL", admin_login)
        self.assertIn("User login", admin_login)

        self.assertEqual(self.client.get("/user").status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(
            self.client.post(
                "/user/login", data={"email": "admin", "password": "Admin@123"}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/admin/login", data={"username": "admin", "password": "Admin@123"}
            ).status_code,
            302,
        )
        self.assertEqual(self.client.get("/admin").status_code, 200)
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_registration_password_hash_and_user_record_isolation(self):
        response = self.client.post(
            "/register",
            data={
                "full_name": "Casey Neighbor",
                "email": "casey@example.com",
                "mobile": "9876543210",
                "address": "4 Garden Lane",
                "district": "Coimbatore",
                "password": "SafePass123",
                "confirm_password": "SafePass123",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        with database.get_db() as db:
            user = db.execute(
                "SELECT password_hash FROM users WHERE email = ?",
                ("casey@example.com",),
            ).fetchone()
            self.assertNotEqual(user["password_hash"], "SafePass123")

        self.client.post(
            "/user/login", data={"email": "asha@example.com", "password": "User@123"}
        )
        own_rows = self.client.get("/user/donations").get_data(as_text=True)
        self.assertIn("Fresh vegetable meal boxes", own_rows)
        self.assertNotIn("Fresh fruit packs", own_rows)

        self.client.post("/logout")
        self.client.post(
            "/user/login", data={"email": "rahul@example.com", "password": "User@123"}
        )
        other_rows = self.client.get("/user/donations").get_data(as_text=True)
        self.assertIn("Fresh fruit packs", other_rows)
        self.assertNotIn("Fresh vegetable meal boxes", other_rows)

    def test_authenticated_pages_and_contact_message(self):
        response = self.client.post(
            "/contact",
            data={
                "name": "Community Member",
                "email": "hello@example.com",
                "message": "I'd like to help.",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        with database.get_db() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM contact_messages").fetchone()[0],
                1,
            )

        self.client.post(
            "/user/login", data={"email": "asha@example.com", "password": "User@123"}
        )
        for path in (
            "/user",
            "/user/donate",
            "/user/request",
            "/user/donations",
            "/user/requests",
            "/user/status",
            "/user/notifications",
            "/user/profile",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        user_dashboard = self.client.get("/user").get_data(as_text=True)
        self.assertIn("Upload food details", user_dashboard)
        self.assertIn("My collection requests", user_dashboard)
        self.assertIn("Food I've requested", user_dashboard)
        donation_form = self.client.get("/user/donate").get_data(as_text=True)
        self.assertIn('value="Asha Kumar" readonly', donation_form)
        self.assertIn('value="9876543210" readonly', donation_form)
        request_form = self.client.get("/user/request").get_data(as_text=True)
        self.assertIn('name="people_count"', request_form)
        self.assertIn('name="required_date"', request_form)
        self.assertIn("12, Lake View Road", request_form)

        self.client.get("/logout")
        self.client.post(
            "/admin/login", data={"username": "admin", "password": "Admin@123"}
        )
        for path in (
            "/admin",
            "/admin/users",
            "/admin/donations",
            "/admin/requests",
            "/admin/distributions",
            "/admin/notifications",
            "/admin/reports",
            "/admin/reports/data",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        admin_dashboard = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("Welcome, Admin!", admin_dashboard)
        self.assertIn("Review donations", admin_dashboard)
        self.assertIn("Update delivery status", admin_dashboard)
        self.assertIn("Generate reports", admin_dashboard)

    def test_pending_quantity_is_reserved_then_distribution_reduces_stock(self):
        with database.get_db() as db:
            donation_id = db.execute(
                "SELECT id FROM food_donations WHERE food_name = ?",
                ("Fresh vegetable meal boxes",),
            ).fetchone()["id"]
        self.client.post(
            "/user/login", data={"email": "asha@example.com", "password": "User@123"}
        )
        self.assertEqual(self.client.get("/user/status").status_code, 200)
        valid_request = {
            "donation_id": str(donation_id),
            "quantity": "40",
            "description": "Food for my family",
            "people_count": "4",
            "required_date": date.today().isoformat(),
            "delivery_address": "12 Lake View Road",
        }
        response = self.client.post("/user/request", data=valid_request)
        self.assertEqual(response.status_code, 302)
        with database.get_db() as db:
            request_data = db.execute(
                """SELECT people_count, required_date, contact_number
                   FROM food_requests WHERE donation_id = ?""",
                (donation_id,),
            ).fetchone()
            self.assertEqual(request_data["people_count"], 4)
            self.assertEqual(request_data["required_date"], date.today().isoformat())
            self.assertEqual(request_data["contact_number"], "9876543210")

        oversubscribed = dict(valid_request, quantity="1")
        response = self.client.post("/user/request", data=oversubscribed)
        self.assertEqual(response.status_code, 200)
        with database.get_db() as db:
            request_id = db.execute(
                "SELECT id FROM food_requests WHERE status = 'Pending'"
            ).fetchone()["id"]
            self.assertIsNotNone(request_id)

        self.client.post("/logout")
        self.client.post(
            "/admin/login", data={"username": "admin", "password": "Admin@123"}
        )
        response = self.client.post(
            f"/admin/requests/{request_id}/status", data={"status": "Approved"}
        )
        self.assertEqual(response.status_code, 302)
        with database.get_db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT remaining_quantity FROM food_donations WHERE id = ?",
                    (donation_id,),
                ).fetchone()[0],
                0,
            )
            distribution = db.execute(
                "SELECT id, status FROM distributions WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            self.assertEqual(distribution["status"], "Scheduled")

        self.client.post(
            f"/admin/distributions/{distribution['id']}/collect"
        )
        with database.get_db() as db:
            request_row = db.execute(
                "SELECT status FROM food_requests WHERE id = ?", (request_id,)
            ).fetchone()
            donation_status = db.execute(
                "SELECT status FROM food_donations WHERE id = ?", (donation_id,)
            ).fetchone()["status"]
            distribution = db.execute(
                "SELECT id, status FROM distributions WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            self.assertEqual(request_row["status"], "Ready for Distribution")
            self.assertEqual(donation_status, "Collected")
            self.assertEqual(distribution["status"], "Collected")

        self.client.post(
            f"/admin/distributions/{distribution['id']}/complete"
        )
        with database.get_db() as db:
            request_row = db.execute(
                "SELECT status FROM food_requests WHERE id = ?", (request_id,)
            ).fetchone()
            distribution = db.execute(
                "SELECT status, completed_at FROM distributions WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            self.assertEqual(request_row["status"], "Distributed")
            self.assertEqual(distribution["status"], "Completed")
            self.assertIsNotNone(distribution["completed_at"])
            self.assertEqual(
                db.execute(
                    "SELECT status FROM food_donations WHERE id = ?", (donation_id,)
                ).fetchone()["status"],
                "Distributed",
            )
            self.assertGreaterEqual(
                db.execute(
                    "SELECT COUNT(*) FROM notifications WHERE user_id = ?",
                    (
                        db.execute(
                            "SELECT id FROM users WHERE email = ?",
                            ("asha@example.com",),
                        ).fetchone()["id"],
                    ),
                ).fetchone()[0],
                3,
            )
        self.client.get("/logout")
        self.client.post(
            "/user/login", data={"email": "asha@example.com", "password": "User@123"}
        )
        tracked = self.client.get("/user/status").get_data(as_text=True)
        self.assertIn("Distributed", tracked)
        self.assertIn("FD-", tracked)
        self.assertIn("FR-", tracked)

    def test_donations_reject_invalid_date_and_quantity(self):
        self.client.post(
            "/user/login", data={"email": "asha@example.com", "password": "User@123"}
        )
        response = self.client.post(
            "/user/donate",
            data={
                "food_name": "Invalid donation",
                "category": "Cooked Meals",
                "quantity": "-2",
                "unit": "servings",
                "description": "Not a valid quantity",
                "pickup_location": "Coimbatore",
                "available_date": date.today().isoformat(),
                "available_time": "12:00",
            },
        )
        self.assertEqual(response.status_code, 200)
        with database.get_db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM food_donations WHERE food_name = 'Invalid donation'"
                ).fetchone()[0],
                0,
            )
            donation_id = db.execute(
                "SELECT id FROM food_donations WHERE status = 'Approved' LIMIT 1"
            ).fetchone()["id"]

        invalid_gps = self.client.post(
            "/user/donate",
            data={
                "food_name": "Invalid GPS donation",
                "category": "Cooked Food",
                "quantity": "2",
                "unit": "kg",
                "description": "Invalid coordinates",
                "pickup_location": "Coimbatore",
                "available_date": date.today().isoformat(),
                "available_time": "12:00",
                "gps_latitude": "91",
                "gps_longitude": "76",
            },
        )
        self.assertEqual(invalid_gps.status_code, 200)

        invalid_request = self.client.post(
            "/user/request",
            data={
                "donation_id": str(donation_id),
                "quantity": "1",
                "people_count": "0",
                "required_date": "2000-01-01",
                "description": "Invalid request",
                "delivery_address": "12 Lake View Road",
            },
        )
        self.assertEqual(invalid_request.status_code, 200)
        with database.get_db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM food_donations WHERE food_name = 'Invalid GPS donation'"
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM food_requests WHERE description = 'Invalid request'"
                ).fetchone()[0],
                0,
            )

    def test_donation_photo_and_pickup_location_are_visible_to_admin(self):
        self.client.post(
            "/user/login", data={"email": "asha@example.com", "password": "User@123"}
        )
        image_data = b"sample food photo"
        with tempfile.TemporaryDirectory() as upload_dir, patch(
            "app.UPLOAD_FOLDER", upload_dir
        ):
            response = self.client.post(
                "/user/donate",
                data={
                    "food_name": "Photo donation",
                    "category": "Cooked Meals",
                    "quantity": "5",
                    "unit": "meals",
                    "description": "Freshly prepared meal boxes",
                    "pickup_location": "25 Garden Street, Coimbatore",
                    "available_date": date.today().isoformat(),
                    "available_time": "12:00",
                    "gps_latitude": "11.0168",
                    "gps_longitude": "76.9558",
                    "image": (io.BytesIO(image_data), "meal.jpg"),
                },
                follow_redirects=True,
            )
            self.assertEqual(response.status_code, 200)

            with database.get_db() as db:
                donation = db.execute(
                    """SELECT image_filename, gps_latitude, gps_longitude
                       FROM food_donations WHERE food_name = ?""",
                    ("Photo donation",),
                ).fetchone()
            self.assertIsNotNone(donation["image_filename"])
            self.assertEqual(donation["gps_latitude"], 11.0168)
            self.assertEqual(donation["gps_longitude"], 76.9558)

            self.client.get("/logout")
            self.client.post(
                "/admin/login", data={"username": "admin", "password": "Admin@123"}
            )
            admin_response = self.client.get("/admin/donations")
            admin_html = admin_response.get_data(as_text=True)
            image_url = f"/uploads/{donation['image_filename']}"

            self.assertEqual(admin_response.status_code, 200)
            self.assertIn("25 Garden Street, Coimbatore", admin_html)
            self.assertIn("Open GPS location", admin_html)
            self.assertIn(f'src="{image_url}"', admin_html)
            image_response = self.client.get(image_url)
            self.assertEqual(image_response.data, image_data)
            image_response.close()

    def test_distribution_photo_is_attached_to_donor_notification(self):
        with database.get_db() as db:
            donor = db.execute(
                "SELECT id FROM users WHERE email = ?", ("asha@example.com",)
            ).fetchone()
            donation = db.execute(
                "SELECT id FROM food_donations WHERE food_name = ?",
                ("Fresh vegetable meal boxes",),
            ).fetchone()

        self.client.post(
            "/user/login", data={"email": "rahul@example.com", "password": "User@123"}
        )
        request_response = self.client.post(
            "/user/request",
            data={
                "donation_id": str(donation["id"]),
                "quantity": "2",
                "description": "Food for my family",
                "people_count": "3",
                "required_date": date.today().isoformat(),
                "delivery_address": "8 Market Street, Coimbatore",
            },
        )
        self.assertEqual(request_response.status_code, 302)
        with database.get_db() as db:
            request_id = db.execute(
                "SELECT id FROM food_requests WHERE user_id != ?",
                (donor["id"],),
            ).fetchone()["id"]

        self.client.get("/logout")
        self.client.post(
            "/admin/login", data={"username": "admin", "password": "Admin@123"}
        )
        self.client.post(
            f"/admin/requests/{request_id}/status", data={"status": "Approved"}
        )
        with database.get_db() as db:
            distribution_id = db.execute(
                "SELECT id FROM distributions WHERE request_id = ?", (request_id,)
            ).fetchone()["id"]
        self.client.post(f"/admin/distributions/{distribution_id}/collect")

        image_data = b"distribution proof photo"
        with tempfile.TemporaryDirectory() as upload_dir, patch(
            "app.UPLOAD_FOLDER", upload_dir
        ):
            invalid_response = self.client.post(
                f"/admin/distributions/{distribution_id}/complete",
                data={"proof_image": (io.BytesIO(b"not an image"), "proof.txt")},
            )
            self.assertEqual(invalid_response.status_code, 302)
            with database.get_db() as db:
                status = db.execute(
                    "SELECT status FROM distributions WHERE id = ?",
                    (distribution_id,),
                ).fetchone()["status"]
            self.assertEqual(status, "Collected")

            response = self.client.post(
                f"/admin/distributions/{distribution_id}/complete",
                data={"proof_image": (io.BytesIO(image_data), "delivery.jpg")},
            )
            self.assertEqual(response.status_code, 302)

            with database.get_db() as db:
                distribution = db.execute(
                    "SELECT proof_image_filename FROM distributions WHERE id = ?",
                    (distribution_id,),
                ).fetchone()
                donor_notification = db.execute(
                    """SELECT message, image_filename FROM notifications
                       WHERE user_id = ? AND image_filename = ?""",
                    (donor["id"], distribution["proof_image_filename"]),
                ).fetchone()
            self.assertIsNotNone(distribution["proof_image_filename"])
            self.assertIn("attached distribution photo", donor_notification["message"])

            image_url = f"/uploads/{distribution['proof_image_filename']}"
            image_response = self.client.get(image_url)
            self.assertEqual(image_response.data, image_data)
            image_response.close()
            admin_page = self.client.get("/admin/distributions").get_data(as_text=True)
            self.assertIn(f'src="{image_url}"', admin_page)

            self.client.get("/logout")
            self.client.post(
                "/user/login",
                data={"email": "asha@example.com", "password": "User@123"},
            )
            notifications = self.client.get("/user/notifications").get_data(as_text=True)
            self.assertIn("attached distribution photo", notifications)
            self.assertIn(f'src="{image_url}"', notifications)


if __name__ == "__main__":
    unittest.main()
