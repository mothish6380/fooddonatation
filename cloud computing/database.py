import os
import sqlite3
from datetime import date, time, timedelta

from werkzeug.security import generate_password_hash


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.environ.get(
    "DATABASE_PATH", os.path.join(BASE_DIR, "food_donation.db")
)


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def get_db():
    connection = sqlite3.connect(DATABASE_PATH, factory=ClosingConnection)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db():
    with get_db() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                mobile TEXT NOT NULL,
                address TEXT NOT NULL,
                district TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS admins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS food_donations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                food_name TEXT NOT NULL,
                category TEXT NOT NULL,
                quantity REAL NOT NULL CHECK(quantity > 0),
                remaining_quantity REAL NOT NULL CHECK(remaining_quantity >= 0),
                unit TEXT NOT NULL DEFAULT 'servings',
                description TEXT NOT NULL,
                image_filename TEXT,
                pickup_location TEXT NOT NULL,
                gps_latitude REAL,
                gps_longitude REAL,
                available_date TEXT NOT NULL,
                available_time TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS food_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                donation_id INTEGER NOT NULL REFERENCES food_donations(id) ON DELETE RESTRICT,
                quantity REAL NOT NULL CHECK(quantity > 0),
                description TEXT NOT NULL,
                contact_number TEXT NOT NULL,
                delivery_address TEXT NOT NULL,
                people_count INTEGER NOT NULL DEFAULT 1,
                required_date TEXT,
                status TEXT NOT NULL DEFAULT 'Pending',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS distributions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL UNIQUE REFERENCES food_requests(id) ON DELETE CASCADE,
                donation_id INTEGER NOT NULL REFERENCES food_donations(id) ON DELETE RESTRICT,
                quantity REAL NOT NULL CHECK(quantity > 0),
                status TEXT NOT NULL DEFAULT 'Scheduled',
                scheduled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completed_at TEXT,
                proof_image_filename TEXT
            );
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                message TEXT NOT NULL,
                image_filename TEXT,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS contact_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

        distribution_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(distributions)")
        }
        if "proof_image_filename" not in distribution_columns:
            db.execute(
                "ALTER TABLE distributions ADD COLUMN proof_image_filename TEXT"
            )

        notification_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(notifications)")
        }
        if "image_filename" not in notification_columns:
            db.execute("ALTER TABLE notifications ADD COLUMN image_filename TEXT")

        donation_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(food_donations)")
        }
        if "gps_latitude" not in donation_columns:
            db.execute("ALTER TABLE food_donations ADD COLUMN gps_latitude REAL")
        if "gps_longitude" not in donation_columns:
            db.execute("ALTER TABLE food_donations ADD COLUMN gps_longitude REAL")

        request_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(food_requests)")
        }
        if "people_count" not in request_columns:
            db.execute(
                "ALTER TABLE food_requests ADD COLUMN people_count INTEGER NOT NULL DEFAULT 1"
            )
        if "required_date" not in request_columns:
            db.execute("ALTER TABLE food_requests ADD COLUMN required_date TEXT")
        db.execute(
            "UPDATE food_requests SET status = 'Distributed' WHERE status = 'Completed'"
        )

        if not db.execute("SELECT id FROM admins LIMIT 1").fetchone():
            db.execute(
                "INSERT INTO admins (username, password_hash) VALUES (?, ?)",
                ("admin", generate_password_hash("Admin@123")),
            )

        if not db.execute("SELECT id FROM users LIMIT 1").fetchone():
            first_user = db.execute(
                """INSERT INTO users
                   (full_name, email, mobile, address, district, password_hash)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    "Asha Kumar",
                    "asha@example.com",
                    "9876543210",
                    "12, Lake View Road",
                    "Coimbatore",
                    generate_password_hash("User@123"),
                ),
            ).lastrowid
            second_user = db.execute(
                """INSERT INTO users
                   (full_name, email, mobile, address, district, password_hash)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    "Rahul Das",
                    "rahul@example.com",
                    "9123456780",
                    "8, Market Street",
                    "Coimbatore",
                    generate_password_hash("User@123"),
                ),
            ).lastrowid
            db.execute(
                """INSERT INTO food_donations
                   (user_id, food_name, category, quantity, remaining_quantity, unit,
                    description, pickup_location, available_date, available_time, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    first_user,
                    "Fresh vegetable meal boxes",
                    "Cooked Meals",
                    40,
                    40,
                    "meals",
                    "Freshly prepared, hygienically packed vegetarian lunch boxes.",
                    "Gandhipuram, Coimbatore",
                    (date.today() + timedelta(days=1)).isoformat(),
                    time(12, 30).strftime("%H:%M"),
                    "Approved",
                ),
            )
            db.execute(
                """INSERT INTO food_donations
                   (user_id, food_name, category, quantity, remaining_quantity, unit,
                    description, pickup_location, available_date, available_time, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    second_user,
                    "Fresh fruit packs",
                    "Fruits",
                    25,
                    25,
                    "packs",
                    "Seasonal fruit packs, suitable for families and children.",
                    "RS Puram, Coimbatore",
                    date.today().isoformat(),
                    time(16, 0).strftime("%H:%M"),
                    "Approved",
                ),
            )
            db.execute(
                """INSERT INTO notifications (user_id, message)
                   VALUES (?, ?), (?, ?)""",
                (
                    first_user,
                    "Welcome! Your community food-sharing dashboard is ready.",
                    second_user,
                    "Welcome! Thank you for joining the food-sharing community.",
                ),
            )
