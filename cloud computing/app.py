import os
import re
import sqlite3
from datetime import date, time as datetime_time
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    send_from_directory,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from database import get_db, init_db


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
FOOD_CATEGORIES = {
    "Cooked Food",
    "Cooked Meals",
    "Raw Food",
    "Grains & Staples",
    "Fruits",
    "Vegetables",
    "Dairy",
    "Packed Food",
    "Packaged Food",
    "Other",
}
FOOD_UNITS = {"kg", "litres", "meals", "servings", "packs", "items"}

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment"),
    UPLOAD_FOLDER=UPLOAD_FOLDER,
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
)
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
init_db()


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("user_id") is None or session.get("role") != "user":
            flash("Please sign in to access your user portal.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("admin_id") is None or session.get("role") != "admin":
            flash("Please sign in to access the admin portal.", "warning")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


def notify(db, user_id, message, image_filename=None):
    db.execute(
        "INSERT INTO notifications (user_id, message, image_filename) VALUES (?, ?, ?)",
        (user_id, message, image_filename),
    )


def sync_donation_status(db, donation_id):
    donation = db.execute(
        "SELECT remaining_quantity FROM food_donations WHERE id = ?", (donation_id,)
    ).fetchone()
    if not donation or donation["remaining_quantity"] > 0:
        return

    distribution_statuses = db.execute(
        "SELECT status FROM distributions WHERE donation_id = ?", (donation_id,)
    ).fetchall()
    statuses = {row["status"] for row in distribution_statuses}
    if statuses and statuses == {"Completed"}:
        db.execute(
            "UPDATE food_donations SET status = 'Distributed' WHERE id = ?",
            (donation_id,),
        )
    elif statuses and statuses.issubset({"Collected", "Completed"}):
        db.execute(
            "UPDATE food_donations SET status = 'Collected' WHERE id = ?",
            (donation_id,),
        )


def allowed_image(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)


def positive_quantity(value):
    try:
        quantity = float(value)
    except (TypeError, ValueError):
        return None
    return quantity if 0 < quantity <= 100000 else None


def valid_date_time(available_date, available_time):
    try:
        day = date.fromisoformat(available_date)
        datetime_time.fromisoformat(available_time)
    except (TypeError, ValueError):
        return False
    return day >= date.today()


def valid_required_date(required_date):
    try:
        day = date.fromisoformat(required_date)
    except (TypeError, ValueError):
        return False
    return day >= date.today()


def positive_people_count(value):
    try:
        count = int(value)
    except (TypeError, ValueError):
        return None
    return count if 1 <= count <= 10000 else None


def parse_coordinates(latitude, longitude):
    if not latitude and not longitude:
        return None, None
    if not latitude or not longitude:
        return None
    try:
        latitude_value = float(latitude)
        longitude_value = float(longitude)
    except (TypeError, ValueError):
        return None
    if not (-90 <= latitude_value <= 90 and -180 <= longitude_value <= 180):
        return None
    return latitude_value, longitude_value


@app.context_processor
def shared_template_data():
    user_name = None
    if session.get("role") == "user":
        with get_db() as db:
            row = db.execute(
                "SELECT full_name FROM users WHERE id = ?", (session.get("user_id"),)
            ).fetchone()
            user_name = row["full_name"] if row else None
    return {"current_user_name": user_name, "today": date.today().isoformat()}


@app.route("/")
def home():
    with get_db() as db:
        stats = {
            "users": db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "meals": db.execute(
                """SELECT COALESCE(SUM(remaining_quantity), 0)
                   FROM food_donations WHERE status = 'Approved'"""
            ).fetchone()[0],
            "distributions": db.execute(
                "SELECT COUNT(*) FROM distributions WHERE status = 'Completed'"
            ).fetchone()[0],
        }
        foods = db.execute(
            """SELECT d.*, u.district FROM food_donations d
               JOIN users u ON u.id = d.user_id
               WHERE d.status = 'Approved' AND d.remaining_quantity > 0
               ORDER BY d.created_at DESC LIMIT 3"""
        ).fetchall()
    return render_template("home.html", stats=stats, foods=foods)


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        message = request.form.get("message", "").strip()
        if (
            not name
            or not message
            or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
        ):
            flash("Please complete every field.", "danger")
        else:
            with get_db() as db:
                db.execute(
                    """INSERT INTO contact_messages (name, email, message)
                       VALUES (?, ?, ?)""",
                    (name, email, message),
                )
            flash("Thanks for reaching out. Our team will be in touch soon.", "success")
            return redirect(url_for("contact"))
    return render_template("contact.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        fields = {
            key: request.form.get(key, "").strip()
            for key in ("full_name", "email", "mobile", "address", "district")
        }
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        errors = []
        if any(not value for value in fields.values()):
            errors.append("Please complete every registration field.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", fields["email"]):
            errors.append("Enter a valid email address.")
        if not re.fullmatch(r"[0-9+\-\s()]{7,20}", fields["mobile"]):
            errors.append("Enter a valid mobile number.")
        if len(password) < 8:
            errors.append("Password must contain at least 8 characters.")
        if password != confirm:
            errors.append("Passwords do not match.")
        if errors:
            for error in errors:
                flash(error, "danger")
            return render_template("auth.html", mode="register", values=fields)

        try:
            with get_db() as db:
                cursor = db.execute(
                    """INSERT INTO users
                       (full_name, email, mobile, address, district, password_hash)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        fields["full_name"],
                        fields["email"],
                        fields["mobile"],
                        fields["address"],
                        fields["district"],
                        generate_password_hash(password),
                    ),
                )
                notify(db, cursor.lastrowid, "Welcome! Your account is ready.")
        except sqlite3.IntegrityError:
            flash("An account with that email address already exists.", "danger")
            return render_template("auth.html", mode="register", values=fields)

        flash("Your account is ready. Please sign in.", "success")
        return redirect(url_for("user_login"))
    return render_template("auth.html", mode="register", values={})


@app.get("/login")
def login():
    return render_template("login_choice.html")


@app.route("/user/login", methods=["GET", "POST"])
def user_login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        with get_db() as db:
            user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session.update(user_id=user["id"], role="user")
            return redirect(url_for("user_dashboard"))
        flash("Email or password is incorrect.", "danger")
    return render_template("auth.html", mode="login", values={})


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with get_db() as db:
            admin = db.execute(
                "SELECT * FROM admins WHERE username = ?", (username,)
            ).fetchone()
        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session.update(admin_id=admin["id"], role="admin")
            return redirect(url_for("admin_dashboard"))
        flash("Username or password is incorrect.", "danger")
    return render_template("auth.html", mode="admin")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("home"))


@app.route("/user")
@user_required
def user_dashboard():
    user_id = session["user_id"]
    with get_db() as db:
        summary = {
            "donations": db.execute(
                "SELECT COUNT(*) FROM food_donations WHERE user_id = ?", (user_id,)
            ).fetchone()[0],
            "pending_donations": db.execute(
                """SELECT COUNT(*) FROM food_donations
                   WHERE user_id = ? AND status = 'Pending'""",
                (user_id,),
            ).fetchone()[0],
            "approved_donations": db.execute(
                """SELECT COUNT(*) FROM food_donations
                   WHERE user_id = ? AND status = 'Approved'""",
                (user_id,),
            ).fetchone()[0],
            "collections": db.execute(
                """SELECT COUNT(*) FROM food_requests r
                   JOIN food_donations d ON d.id = r.donation_id
                   WHERE d.user_id = ?""",
                (user_id,),
            ).fetchone()[0],
            "requests": db.execute(
                "SELECT COUNT(*) FROM food_requests WHERE user_id = ?", (user_id,)
            ).fetchone()[0],
            "pending": db.execute(
                "SELECT COUNT(*) FROM food_requests WHERE user_id = ? AND status = 'Pending'",
                (user_id,),
            ).fetchone()[0],
        }
        donations = db.execute(
            "SELECT * FROM food_donations WHERE user_id = ? ORDER BY created_at DESC LIMIT 5",
            (user_id,),
        ).fetchall()
        collection_requests = db.execute(
            """SELECT r.id, r.quantity, r.status, r.created_at,
               r.delivery_address, u.full_name, d.food_name, d.unit,
               x.status AS distribution_status
               FROM food_requests r
               JOIN users u ON u.id = r.user_id
               JOIN food_donations d ON d.id = r.donation_id
               LEFT JOIN distributions x ON x.request_id = r.id
               WHERE d.user_id = ?
               ORDER BY r.created_at DESC LIMIT 5""",
            (user_id,),
        ).fetchall()
        requests = db.execute(
            """SELECT r.*, d.food_name FROM food_requests r
               JOIN food_donations d ON d.id = r.donation_id
               WHERE r.user_id = ? ORDER BY r.created_at DESC LIMIT 5""",
            (user_id,),
        ).fetchall()
    return render_template(
        "user_dashboard.html",
        summary=summary,
        donations=donations,
        collection_requests=collection_requests,
        requests=requests,
    )


@app.route("/user/donate", methods=["GET", "POST"])
@user_required
def donate():
    with get_db() as db:
        profile = db.execute(
            "SELECT full_name, mobile, address FROM users WHERE id = ?",
            (session["user_id"],),
        ).fetchone()
    if not profile:
        abort(404)

    if request.method == "POST":
        name = request.form.get("food_name", "").strip()
        category = request.form.get("category", "").strip()
        quantity = positive_quantity(request.form.get("quantity"))
        unit = request.form.get("unit", "servings").strip()
        description = request.form.get("description", "").strip()
        location = request.form.get("pickup_location", "").strip()
        available_date = request.form.get("available_date", "").strip()
        available_time = request.form.get("available_time", "").strip()
        coordinates = parse_coordinates(
            request.form.get("gps_latitude", "").strip(),
            request.form.get("gps_longitude", "").strip(),
        )
        image = request.files.get("image")
        if (
            not all((name, category, quantity, unit, description, location, available_date, available_time))
            or category not in FOOD_CATEGORIES
            or unit not in FOOD_UNITS
            or not valid_date_time(available_date, available_time)
        ):
            flash("Complete all required fields and enter a valid quantity.", "danger")
        elif coordinates is None:
            flash("Use the location button again or clear the GPS location.", "danger")
        elif image and image.filename and not allowed_image(image.filename):
            flash("Upload a PNG, JPG, JPEG, or WEBP image.", "danger")
        else:
            filename = None
            if image and image.filename:
                filename = secure_filename(image.filename)
                stem, extension = os.path.splitext(filename)
                filename = f"{stem[:60]}-{session['user_id']}-{os.urandom(4).hex()}{extension.lower()}"
                image.save(os.path.join(UPLOAD_FOLDER, filename))
            with get_db() as db:
                donation_id = db.execute(
                    """INSERT INTO food_donations
                       (user_id, food_name, category, quantity, remaining_quantity, unit,
                        description, image_filename, pickup_location, gps_latitude, gps_longitude,
                        available_date, available_time)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        session["user_id"], name, category, quantity, quantity, unit,
                        description, filename, location, coordinates[0], coordinates[1],
                        available_date, available_time,
                    ),
                ).lastrowid
                notify(
                    db,
                    session["user_id"],
                    f"Your donation FD-{donation_id:05d} ({name}) has been submitted for review.",
                )
            flash(
                f"Donation FD-{donation_id:05d} registered and submitted for admin review.",
                "success",
            )
            return redirect(url_for("my_donations"))
    return render_template("donate.html", profile=profile)


@app.route("/food")
def available_food():
    with get_db() as db:
        foods = db.execute(
            """SELECT d.*, u.district FROM food_donations d
               JOIN users u ON u.id = d.user_id
               WHERE d.status = 'Approved' AND d.remaining_quantity > 0
               ORDER BY d.available_date, d.available_time"""
        ).fetchall()
    return render_template("food.html", foods=foods)


@app.route("/user/request", methods=["GET", "POST"])
@user_required
def request_food():
    with get_db() as db:
        profile = db.execute(
            "SELECT full_name, mobile, address FROM users WHERE id = ?",
            (session["user_id"],),
        ).fetchone()
        foods = db.execute(
            """SELECT id, food_name, category, remaining_quantity, unit, pickup_location
               FROM food_donations WHERE status = 'Approved' AND remaining_quantity > 0
               ORDER BY food_name"""
        ).fetchall()
    if not profile:
        abort(404)

    if request.method == "POST":
        donation_id = request.form.get("donation_id", type=int)
        quantity = positive_quantity(request.form.get("quantity"))
        description = request.form.get("description", "").strip()
        people_count = positive_people_count(request.form.get("people_count"))
        required_date = request.form.get("required_date", "").strip()
        contact_number = profile["mobile"]
        address = request.form.get("delivery_address", "").strip()
        if (
            not donation_id
            or not quantity
            or not people_count
            or not valid_required_date(required_date)
            or not all((description, contact_number, address))
            or not re.fullmatch(r"[0-9+\-\s()]{7,20}", contact_number)
        ):
            flash(
                "Choose food, enter a valid quantity, people count, required date, and complete all fields.",
                "danger",
            )
        else:
            with get_db() as db:
                db.execute("BEGIN IMMEDIATE")
                donation = db.execute(
                    """SELECT * FROM food_donations
                       WHERE id = ? AND status = 'Approved'""",
                    (donation_id,),
                ).fetchone()
                pending = db.execute(
                    """SELECT COALESCE(SUM(quantity), 0) FROM food_requests
                       WHERE donation_id = ? AND status = 'Pending'""",
                    (donation_id,),
                ).fetchone()[0]
                if not donation or quantity > donation["remaining_quantity"] - pending:
                    flash("That quantity is no longer available. Please choose a smaller amount.", "danger")
                else:
                    request_id = db.execute(
                        """INSERT INTO food_requests
                           (user_id, donation_id, quantity, description, contact_number,
                            delivery_address, people_count, required_date)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            session["user_id"], donation_id, quantity, description,
                            contact_number, address, people_count, required_date,
                        ),
                    ).lastrowid
                    notify(db, session["user_id"], f"Your request for {donation['food_name']} was submitted.")
                    flash(
                        f"Food request FR-{request_id:05d} submitted. Track it in My Food Requests.",
                        "success",
                    )
                    return redirect(url_for("my_requests"))
    if not profile:
        abort(404)
    return render_template("request_food.html", foods=foods, profile=profile)


@app.route("/user/donations")
@user_required
def my_donations():
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM food_donations WHERE user_id = ? ORDER BY created_at DESC",
            (session["user_id"],),
        ).fetchall()
    return render_template("records.html", mode="donations", rows=rows)


@app.route("/user/requests")
@user_required
def my_requests():
    with get_db() as db:
        rows = db.execute(
            """SELECT r.*, d.food_name, d.category, d.unit,
               x.status AS distribution_status
               FROM food_requests r JOIN food_donations d ON d.id = r.donation_id
               LEFT JOIN distributions x ON x.request_id = r.id
               WHERE r.user_id = ? ORDER BY r.created_at DESC""",
            (session["user_id"],),
        ).fetchall()
    return render_template("records.html", mode="requests", rows=rows)


@app.route("/user/status")
@user_required
def track_status():
    user_id = session["user_id"]
    with get_db() as db:
        donations = db.execute(
            """SELECT id, food_name, category, status, created_at
               FROM food_donations WHERE user_id = ? ORDER BY created_at DESC""",
            (user_id,),
        ).fetchall()
        requests = db.execute(
            """SELECT r.id, r.status, r.created_at, d.food_name,
               x.status AS distribution_status
               FROM food_requests r JOIN food_donations d ON d.id = r.donation_id
               LEFT JOIN distributions x ON x.request_id = r.id
               WHERE r.user_id = ? ORDER BY r.created_at DESC""",
            (user_id,),
        ).fetchall()
    return render_template(
        "track_status.html", donations=donations, requests=requests
    )


@app.route("/user/notifications")
@user_required
def user_notifications():
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC",
            (session["user_id"],),
        ).fetchall()
        db.execute(
            "UPDATE notifications SET is_read = 1 WHERE user_id = ?",
            (session["user_id"],),
        )
    return render_template("notifications.html", rows=rows)


@app.route("/user/profile", methods=["GET", "POST"])
@user_required
def profile():
    with get_db() as db:
        user = db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        if request.method == "POST":
            fields = {
                key: request.form.get(key, "").strip()
                for key in ("full_name", "email", "mobile", "address", "district")
            }
            if not all(fields.values()) or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", fields["email"]):
                flash("Enter valid information in every profile field.", "danger")
            else:
                try:
                    db.execute(
                        """UPDATE users SET full_name = ?, email = ?, mobile = ?,
                           address = ?, district = ? WHERE id = ?""",
                        (*fields.values(), session["user_id"]),
                    )
                    flash("Profile updated.", "success")
                    return redirect(url_for("profile"))
                except sqlite3.IntegrityError:
                    flash("That email address is already in use.", "danger")
    return render_template("profile.html", user=user)


@app.route("/admin")
@admin_required
def admin_dashboard():
    with get_db() as db:
        summary = {
            "users": db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "donors": db.execute(
                "SELECT COUNT(DISTINCT user_id) FROM food_donations"
            ).fetchone()[0],
            "donations": db.execute("SELECT COUNT(*) FROM food_donations").fetchone()[0],
            "pending_donations": db.execute(
                "SELECT COUNT(*) FROM food_donations WHERE status = 'Pending'"
            ).fetchone()[0],
            "requests": db.execute("SELECT COUNT(*) FROM food_requests").fetchone()[0],
            "available": db.execute(
                """SELECT COALESCE(SUM(remaining_quantity), 0) FROM food_donations
                   WHERE status = 'Approved'"""
            ).fetchone()[0],
            "completed": db.execute(
                "SELECT COUNT(*) FROM distributions WHERE status = 'Completed'"
            ).fetchone()[0],
            "pending": db.execute(
                "SELECT COUNT(*) FROM food_requests WHERE status = 'Pending'"
            ).fetchone()[0],
        }
        recent = db.execute(
            """SELECT r.*, u.full_name, d.food_name, d.unit FROM food_requests r
               JOIN users u ON u.id = r.user_id
               JOIN food_donations d ON d.id = r.donation_id
               ORDER BY r.created_at DESC LIMIT 6"""
        ).fetchall()
        recent_donations = db.execute(
            """SELECT d.id, d.food_name, d.category, d.image_filename,
               d.pickup_location, d.created_at, u.full_name
               FROM food_donations d JOIN users u ON u.id = d.user_id
               WHERE d.status = 'Pending'
               ORDER BY d.created_at DESC LIMIT 3"""
        ).fetchall()
        recent_distributions = db.execute(
            """SELECT x.id, x.status, x.scheduled_at, x.completed_at,
               r.delivery_address, u.full_name, d.food_name
               FROM distributions x
               JOIN food_requests r ON r.id = x.request_id
               JOIN users u ON u.id = r.user_id
               JOIN food_donations d ON d.id = x.donation_id
               ORDER BY x.scheduled_at DESC LIMIT 3"""
        ).fetchall()
    return render_template(
        "admin_dashboard.html",
        summary=summary,
        recent=recent,
        recent_donations=recent_donations,
        recent_distributions=recent_distributions,
    )


@app.route("/admin/users")
@admin_required
def admin_users():
    with get_db() as db:
        rows = db.execute(
            """SELECT u.id, u.full_name, u.email, u.mobile, u.district, u.created_at,
               COUNT(DISTINCT d.id) AS donation_count,
               COUNT(DISTINCT r.id) AS request_count
               FROM users u LEFT JOIN food_donations d ON d.user_id = u.id
               LEFT JOIN food_requests r ON r.user_id = u.id
               GROUP BY u.id ORDER BY u.created_at DESC"""
        ).fetchall()
    return render_template("admin_users.html", rows=rows)


@app.route("/admin/donations")
@admin_required
def admin_donations():
    with get_db() as db:
        rows = db.execute(
            """SELECT d.*, u.full_name, u.email FROM food_donations d
               JOIN users u ON u.id = d.user_id ORDER BY d.created_at DESC"""
        ).fetchall()
    return render_template("admin_donations.html", rows=rows)


@app.post("/admin/donations/<int:donation_id>/status")
@admin_required
def update_donation(donation_id):
    status = request.form.get("status")
    if status not in {"Approved", "Rejected"}:
        abort(400)
    with get_db() as db:
        donation = db.execute(
            "SELECT * FROM food_donations WHERE id = ?", (donation_id,)
        ).fetchone()
        if not donation:
            abort(404)
        if donation["status"] != "Pending":
            flash("This donation has already been reviewed.", "warning")
            return redirect(url_for("admin_donations"))
        db.execute("UPDATE food_donations SET status = ? WHERE id = ?", (status, donation_id))
        notify(db, donation["user_id"], f'Your donation "{donation["food_name"]}" was {status.lower()}.')
    flash(f"Donation {status.lower()}.", "success")
    return redirect(url_for("admin_donations"))


@app.route("/admin/requests")
@admin_required
def admin_requests():
    with get_db() as db:
        rows = db.execute(
            """SELECT r.*, u.full_name, d.food_name, d.unit,
               x.id AS distribution_id, x.status AS distribution_status
               FROM food_requests r JOIN users u ON u.id = r.user_id
               JOIN food_donations d ON d.id = r.donation_id
               LEFT JOIN distributions x ON x.request_id = r.id
               ORDER BY r.created_at DESC"""
        ).fetchall()
    return render_template("admin_requests.html", rows=rows)


@app.post("/admin/requests/<int:request_id>/status")
@admin_required
def update_request(request_id):
    action = request.form.get("status")
    if action not in {"Approved", "Rejected"}:
        abort(400)
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        record = db.execute(
            """SELECT r.*, d.food_name, d.remaining_quantity, d.status AS donation_status
               FROM food_requests r JOIN food_donations d ON d.id = r.donation_id
               WHERE r.id = ?""",
            (request_id,),
        ).fetchone()
        if not record:
            abort(404)
        if record["status"] != "Pending":
            flash("This request has already been processed.", "warning")
        elif action == "Approved":
            other_pending = db.execute(
                """SELECT COALESCE(SUM(quantity), 0) FROM food_requests
                   WHERE donation_id = ? AND status = 'Pending' AND id != ?""",
                (record["donation_id"], request_id),
            ).fetchone()[0]
            if (
                record["donation_status"] != "Approved"
                or record["quantity"] > record["remaining_quantity"]
            ):
                action = "Rejected"
                db.execute(
                    "UPDATE food_requests SET status = 'Rejected' WHERE id = ?", (request_id,)
                )
                notify(db, record["user_id"], f'Your request for {record["food_name"]} was rejected because food is no longer available.')
                flash("Not enough available food remains; request was rejected.", "warning")
            else:
                db.execute(
                    "UPDATE food_donations SET remaining_quantity = remaining_quantity - ? WHERE id = ?",
                    (record["quantity"], record["donation_id"]),
                )
                db.execute(
                    "UPDATE food_requests SET status = 'Approved' WHERE id = ?", (request_id,)
                )
                db.execute(
                    """INSERT INTO distributions (request_id, donation_id, quantity)
                       VALUES (?, ?, ?)""",
                    (request_id, record["donation_id"], record["quantity"]),
                )
                notify(
                    db,
                    record["user_id"],
                    f'Your request for {record["food_name"]} was approved. The team is arranging collection.',
                )
                flash("Request approved and food reserved for distribution.", "success")
        else:
            db.execute(
                "UPDATE food_requests SET status = 'Rejected' WHERE id = ?", (request_id,)
            )
            notify(db, record["user_id"], f'Your request for {record["food_name"]} was rejected.')
            flash("Request rejected.", "info")
    return redirect(url_for("admin_requests"))


@app.route("/admin/distributions")
@admin_required
def admin_distributions():
    with get_db() as db:
        rows = db.execute(
            """SELECT x.*, r.delivery_address, r.contact_number, r.user_id,
               r.people_count, r.required_date,
               u.full_name, d.food_name, d.unit
               FROM distributions x JOIN food_requests r ON r.id = x.request_id
               JOIN users u ON u.id = r.user_id
               JOIN food_donations d ON d.id = x.donation_id
               ORDER BY x.scheduled_at DESC"""
        ).fetchall()
    return render_template("admin_distributions.html", rows=rows)


@app.post("/admin/distributions/<int:distribution_id>/complete")
@admin_required
def complete_distribution(distribution_id):
    proof_image = request.files.get("proof_image")
    if proof_image and proof_image.filename and not allowed_image(proof_image.filename):
        flash("Upload a PNG, JPG, JPEG, or WEBP distribution photo.", "danger")
        return redirect(url_for("admin_distributions"))

    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        record = db.execute(
            """SELECT x.*, r.user_id, d.user_id AS donor_user_id,
               d.food_name, d.id AS donation_id FROM distributions x
               JOIN food_requests r ON r.id = x.request_id
               JOIN food_donations d ON d.id = x.donation_id
               WHERE x.id = ?""",
            (distribution_id,),
        ).fetchone()
        if not record:
            abort(404)
        if record["status"] == "Collected":
            proof_filename = None
            if proof_image and proof_image.filename:
                extension = os.path.splitext(proof_image.filename)[1].lower()
                proof_filename = (
                    f"distribution-{distribution_id}-{os.urandom(8).hex()}{extension}"
                )
                proof_image.save(os.path.join(UPLOAD_FOLDER, proof_filename))
            db.execute(
                """UPDATE distributions SET status = 'Completed',
                   completed_at = CURRENT_TIMESTAMP, proof_image_filename = ?
                   WHERE id = ?""",
                (proof_filename, distribution_id),
            )
            db.execute(
                "UPDATE food_requests SET status = 'Distributed' WHERE id = ?",
                (record["request_id"],),
            )
            sync_donation_status(db, record["donation_id"])
            notify(
                db,
                record["user_id"],
                f'Your request for {record["food_name"]} has been distributed.',
                proof_filename,
            )
            if record["donor_user_id"] != record["user_id"]:
                donor_message = (
                    f'Your donation of {record["food_name"]} has been distributed.'
                )
                if proof_filename:
                    donor_message += " See the attached distribution photo."
                notify(
                    db,
                    record["donor_user_id"],
                    donor_message,
                    proof_filename,
                )
            flash("Food marked as distributed.", "success")
        elif record["status"] == "Scheduled":
            flash("Mark the food as collected before confirming delivery.", "warning")
        else:
            flash("This distribution has already been completed.", "info")
    return redirect(url_for("admin_distributions"))


@app.post("/admin/distributions/<int:distribution_id>/collect")
@admin_required
def collect_distribution(distribution_id):
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        record = db.execute(
            """SELECT x.*, r.user_id, d.user_id AS donor_user_id,
               d.food_name, d.id AS donation_id
               FROM distributions x
               JOIN food_requests r ON r.id = x.request_id
               JOIN food_donations d ON d.id = x.donation_id
               WHERE x.id = ?""",
            (distribution_id,),
        ).fetchone()
        if not record:
            abort(404)
        if record["status"] != "Scheduled":
            flash("This distribution is not waiting for collection.", "info")
        else:
            db.execute(
                "UPDATE distributions SET status = 'Collected' WHERE id = ?",
                (distribution_id,),
            )
            db.execute(
                "UPDATE food_requests SET status = 'Ready for Distribution' WHERE id = ?",
                (record["request_id"],),
            )
            sync_donation_status(db, record["donation_id"])
            notify(
                db,
                record["user_id"],
                f'Your request for {record["food_name"]} is ready for distribution.',
            )
            if record["donor_user_id"] != record["user_id"]:
                notify(
                    db,
                    record["donor_user_id"],
                    f'Your donation of {record["food_name"]} has been collected.',
                )
            flash("Food marked as collected and ready for distribution.", "success")
    return redirect(url_for("admin_distributions"))


@app.route("/admin/notifications")
@admin_required
def admin_notifications():
    with get_db() as db:
        rows = db.execute(
            """SELECT n.*, u.full_name, u.email FROM notifications n
               JOIN users u ON u.id = n.user_id ORDER BY n.created_at DESC LIMIT 100"""
        ).fetchall()
    return render_template("admin_notifications.html", rows=rows)


@app.route("/admin/reports")
@admin_required
def admin_reports():
    with get_db() as db:
        daily = db.execute(
            """SELECT date(created_at) AS period, COUNT(*) AS count
               FROM food_requests WHERE date(created_at) >= date('now', '-6 days')
               GROUP BY date(created_at) ORDER BY period"""
        ).fetchall()
        monthly = db.execute(
            """SELECT strftime('%Y-%m', created_at) AS period, COUNT(*) AS count
               FROM food_requests GROUP BY strftime('%Y-%m', created_at)
               ORDER BY period DESC LIMIT 6"""
        ).fetchall()
        totals = {
            "donations": db.execute("SELECT COUNT(*) FROM food_donations").fetchone()[0],
            "requests": db.execute("SELECT COUNT(*) FROM food_requests").fetchone()[0],
            "completed": db.execute(
                "SELECT COUNT(*) FROM distributions WHERE status = 'Completed'"
            ).fetchone()[0],
        }
    return render_template(
        "admin_reports.html", daily=daily, monthly=list(reversed(monthly)), totals=totals
    )


@app.route("/admin/reports/data")
@admin_required
def report_data():
    with get_db() as db:
        daily = db.execute(
            """SELECT date(created_at) AS period, COUNT(*) AS count
               FROM food_requests WHERE date(created_at) >= date('now', '-6 days')
               GROUP BY date(created_at) ORDER BY period"""
        ).fetchall()
        monthly = db.execute(
            """SELECT strftime('%Y-%m', created_at) AS period, COUNT(*) AS count
               FROM food_requests GROUP BY strftime('%Y-%m', created_at)
               ORDER BY period DESC LIMIT 6"""
        ).fetchall()
    return jsonify(
        daily={"labels": [r["period"] for r in daily], "data": [r["count"] for r in daily]},
        monthly={
            "labels": [r["period"] for r in reversed(monthly)],
            "data": [r["count"] for r in reversed(monthly)],
        },
    )


@app.errorhandler(413)
def file_too_large(_error):
    flash("Image uploads must be 5 MB or smaller.", "danger")
    return redirect(url_for("donate"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
