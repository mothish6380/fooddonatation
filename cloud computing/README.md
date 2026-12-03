# Cloud-Based Food Donation & Distribution System

A responsive Flask and SQLite college project for sharing surplus food with a local community. It includes a public home page, one user portal, and one separate admin portal.

## Run locally

1. Use Python 3.10 or newer.
2. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Start the server from this folder:

   ```powershell
   python app.py
   ```

4. Open `http://127.0.0.1:5000`.

The SQLite database (`food_donation.db`) and `uploads/` folder are initialized automatically on first run. Sample community members and available food are seeded into an empty database.

## Demo accounts

| Portal | Username / email | Password |
| --- | --- | --- |
| User | `asha@example.com` | `User@123` |
| User | `rahul@example.com` | `User@123` |
| Admin | `admin` | `Admin@123` |

The Login page (`/login`) lets visitors choose a User or Admin sign-in. The forms are at `/user/login` and `/admin/login`.

Change demo passwords and configure a strong `SECRET_KEY` environment variable before using the app beyond a local demonstration.

## Included workflows

- User registration, password hashing, login, profile editing, and session-based access control.
- Food donations with profile-filled donor details, optional image and GPS capture, generated donation IDs, and admin review.
- Available-food browsing and quantity-checked requests with profile-filled contact details, people count, required date, and request IDs.
- User donation/request records and a combined status-tracking page.
- Admin review of donations and requests, collection and distribution status updates, optional distribution proof photos captured or uploaded by admins, and in-website photo notifications for donors and recipients.
- User notifications when donations or requests are approved, rejected, collected, ready for distribution, or distributed.
- Daily and monthly request charts and printable reports.
- Responsive layouts for desktop and mobile.

Only the user and admin portals have authentication pages. The public site is available without an account.
