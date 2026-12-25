# DreamStay – Hotel Booking Management System

DreamStay is a Django-based Hotel Booking Management System developed as a BCA final-year academic project. It provides customer registration and login, room booking, booking management, payment options, food ordering, admin management, and other hotel-related functionalities, including the built-in AI Assistant.

## Student Details

- **Student Name:** Madhuprabha.R
- **Course:** BCA – 3rd Year
- **College:** Government First Grade College, Hebbala, Bengaluru
- **Academic Year:** 2026–2027

## Key Features

- **Customer & Admin Dual Authentication:** Separate, independent session handling for Customer Login (`/login/`) and Admin Login (`/admin-login/`).
- **Room Browsing & Availability Checking:** Search rooms by check-in/check-out dates, guests, and room count before booking.
- **Booking & Confirmation Workflow:** Complete bookings with guest details and location, duplicate-submit protection, admin confirmation with room assignment, and customer check-in.
- **Payment Options (Demo Mode):** UPI, Card, and Pay at Hotel with transaction logging.
- **Cancellation & Refund Tracking:** Cancel eligible bookings and track live refund status.
- **Restaurant & In-Room Food Ordering:** Menu browsing, cart, checkout linked to assigned room number, and live order status tracking.
- **Airport & Local Transport Booking:** Airport pickup/drop, hotel pickup/drop, and van service requests.
- **Customer Dashboard & Notifications:** Booking history, orders, transport requests, profile management, and unread notification alerts.
- **Admin Dashboard & Django Admin:** Operations, bookings, room availability/pricing, food orders, payments, refunds, customers, reviews, contact messages, transport, notifications log, and revenue reports.
- **DreamStay AI Assistant:** Floating bottom-right concierge widget backed by the live database (plus optional OpenAI or Ollama support via environment variables).
- **Emergency Login Footer Links:** Independent Admin Login and Customer Login links in the footer.

## Project Structure

- `HotelBookingSystem/` – Django project settings, URLs, WSGI/ASGI
- `booking/` – Main Django app (models, views, URLs, forms, middleware, templates, static files, migrations, fixtures)
- `templates/admin/` – Custom Django admin & reports dashboard templates
- `media/food/` – Food menu images
- `requirements.txt` – Python dependencies
- `Procfile`, `build.sh`, `render.yaml` – Production deployment configuration for Render

## Local Setup

```bash
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py seed_catalog
python manage.py createsuperuser
python manage.py runserver
```

Open `http://127.0.0.1:8000/`.

## Environment Variables

Copy `.env.example` to set production variables on your hosting platform (never commit `.env` or secret keys):

- `DJANGO_SECRET_KEY` – Strong secret key for production
- `DJANGO_DEBUG` – `False` in production (`True` for local development)
- `DJANGO_ALLOWED_HOSTS` – Comma-separated allowed hostnames (automatically includes Render hostname via `RENDER_EXTERNAL_HOSTNAME`)
- `DJANGO_CSRF_TRUSTED_ORIGINS` – Optional comma-separated trusted HTTPS origins
- `DATABASE_URL` – Optional PostgreSQL connection URL (defaults to SQLite locally)
- `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_PASSWORD`, `DJANGO_SUPERUSER_EMAIL` – Optional initial admin account for automated seeding
- `OPENAI_API_KEY` / `OPENAI_MODEL` – Optional OpenAI integration for the AI Assistant
- `OLLAMA_ENABLED` / `OLLAMA_BASE_URL` / `OLLAMA_MODEL` – Optional local Ollama integration
