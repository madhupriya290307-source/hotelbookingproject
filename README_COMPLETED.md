# DreamStay Hotel Booking Management System – Completed Version

This copy preserves the existing DreamStay project and adds the remaining college-project features without replacing the existing booking, restaurant, payment, transport, review, or dashboard pages.

## Added / fixed
- Fixed the Home page duplicate hotel-image strip: the Why Choose section is now a clean light section.
- Added `ContactMessage` model so Contact form submissions are stored in the database.
- Added Contact Messages to Django Admin with search, filters and mark-as-read action.
- Added Reviews to Django Admin.
- Added a staff-only Admin Dashboard & Reports page at `/admin-dashboard/`.
- Added monthly room + food revenue reporting, booking counts, room summary, food orders, transport bookings and unread messages.
- Added a direct Admin Reports link for staff users in the sidebar.
- Removed duplicate `food_payment_success` definition.
- Removed generated `__pycache__`, `.pyc` and `venv` from this submission copy.
- Added `requirements.txt`.

## Run
```text
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 8001
```

The existing `db.sqlite3` and `media` folder are included, so your existing data is retained in this copy.

For the custom reports page, log in with a Django staff/superuser account and open `/admin-dashboard/`.
