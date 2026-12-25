from decimal import Decimal
from datetime import datetime, timedelta
from functools import wraps
import json
import logging
import os
import urllib.error
import urllib.request
import uuid

from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Min, Q, Sum
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from .auth_middleware import (
    CUSTOMER_LAST_URL_KEY,
    is_safe_customer_return_url,
    login_admin,
    login_customer,
    logout_admin,
    logout_customer,
)
from .forms import AvailabilityForm
from .models import (
    Booking,
    BookingRefund,
    ContactMessage,
    CustomerProfile,
    FoodItem,
    FoodOrder,
    Hotel,
    Notification,
    OrderItem,
    Payment,
    Review,
    Room,
    TransportBooking,
)


# =====================================================
# HELPERS & ACCESS CONTROL
# =====================================================

def admin_required(view_func):
    """Allow only authenticated staff/superusers via the isolated Admin session."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        admin_user = getattr(request, "admin_user", request.user)
        if not admin_user.is_authenticated:
            login_url = reverse("admin_login")
            return redirect(f"{login_url}?next={request.get_full_path()}")
        if not (admin_user.is_staff or admin_user.is_superuser):
            return render(
                request,
                "access_denied.html",
                {"message": "You do not have permission to access the admin dashboard. Please sign in with an authorized administrator account."},
                status=403,
            )
        return view_func(request, *args, **kwargs)
    return _wrapped


def _set_no_cache_headers(response):
    """Ensure booking status pages always display the latest server state."""
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response


def notify_user(user, title, message, booking=None, food_order=None):
    """Create a persistent in-website notification for a specific customer."""
    if not user:
        return None
    return Notification.objects.create(
        user=user,
        booking=booking,
        food_order=food_order,
        title=title,
        message=message,
    )


def notify_booking_assigned(booking):
    """Send rich booking confirmation + room assignment notification."""
    if not booking.user or not booking.assigned_room:
        return None
    room_no = booking.assigned_room.room_number
    title = f"Booking Confirmed — Room {room_no} Assigned!"
    message = (
        f"Your booking #{booking.id} has been confirmed and your room has been assigned.\n"
        f"Assigned Room Number: {room_no}\n"
        f"Room Type: {booking.room_type}\n"
        f"Check-in Date: {booking.check_in.strftime('%d %b %Y')}\n"
        f"Check-out Date: {booking.check_out.strftime('%d %b %Y')}\n"
        f"You can now check in from My Bookings."
    )
    return notify_user(booking.user, title, message, booking=booking)


def get_available_rooms_for_booking(booking):
    """
    Return rooms matching booking.room_type that are marked available
    and are NOT already assigned to another active (confirmed/checked_in)
    booking overlapping [booking.check_in, booking.check_out).
    """
    overlapping_room_ids = (
        Booking.objects.filter(
            assigned_room__isnull=False,
            booking_status__in=["confirmed", "checked_in"],
            check_in__lt=booking.check_out,
            check_out__gt=booking.check_in,
        )
        .exclude(pk=booking.pk)
        .values_list("assigned_room_id", flat=True)
    )
    return (
        Room.objects.filter(
            room_type__iexact=(booking.room_type or "").strip(),
            available=True,
        )
        .exclude(id__in=overlapping_room_ids)
        .order_by("room_number")
    )


def get_active_room_bookings(user):
    """
    Return the customer's active bookings that are confirmed or checked in
    AND have an assigned room number (eligible for room-delivery food orders).
    """
    if not user or not user.is_authenticated:
        return Booking.objects.none()
    return (
        Booking.objects.select_related("assigned_room")
        .filter(
            user=user,
            booking_status__in=["confirmed", "checked_in"],
            assigned_room__isnull=False,
        )
        .order_by("-booking_status", "-check_in", "-created_at")
    )


def get_user_phone(user):
    profile = CustomerProfile.objects.filter(user=user).first()
    return profile.phone if profile else ""


def food_status_description(status):
    messages_map = {
        "Pending": "Your food order has been received and is waiting for kitchen confirmation.",
        "Confirmed": "Your food order has been confirmed by the restaurant.",
        "Preparing": "Our kitchen is preparing your food.",
        "Out for Delivery": "Your food is on the way to your room!",
        "Ready": "Your food is ready for delivery.",
        "Delivered": "Your food order has been delivered to your room. Enjoy your meal!",
        "Cancelled": "This food order has been cancelled.",
    }
    return messages_map.get(status, "Your order is being processed.")


# =====================================================
# MAIN PAGES
# =====================================================

def index(request):
    return render(request, "index.html")


def home(request):
    return render(request, "index.html")


def rooms(request):
    deluxe_room = Room.objects.filter(room_type__icontains="Deluxe").first()
    executive_room = Room.objects.filter(room_type__icontains="Executive").first()
    suite_room = Room.objects.filter(room_type__icontains="Suite").first()
    twin_room = Room.objects.filter(room_type__icontains="Twin").first()

    context = {
        "deluxe_room": deluxe_room,
        "executive_room": executive_room,
        "suite_room": suite_room,
        "twin_room": twin_room,
    }
    return render(request, "rooms.html", context)


def about(request):
    return render(request, "about.html")


def services(request):
    return render(request, "services.html")


def gallery(request):
    return render(request, "gallery.html")


def bangalore_guide(request):
    return render(request, "bangalore_guide.html")


# =====================================================
# AVAILABILITY & BOOKING
# =====================================================

def _room_availability(room_type, check_in, check_out):
    """
    Return the number of rooms of this type available for every night
    in the requested stay.
    """
    total_rooms = Room.objects.filter(
        room_type__iexact=room_type,
        available=True,
    ).count()

    if total_rooms == 0:
        return 0

    minimum_available = total_rooms
    night = check_in
    while night < check_out:
        booked = Booking.objects.filter(
            room_type__iexact=room_type,
            booking_status__in=["pending", "confirmed", "checked_in"],
            check_in__lte=night,
            check_out__gt=night,
        )
        booked_count = sum(item.rooms for item in booked)
        minimum_available = min(
            minimum_available,
            max(0, total_rooms - booked_count),
        )
        night += timedelta(days=1)

    return minimum_available


def availability_search(request):
    """Search all room types for the requested stay, room count and guest count."""
    data = {
        "check_in": request.GET.get("check_in", "").strip(),
        "check_out": request.GET.get("check_out", "").strip(),
        "guests": request.GET.get("guests", "2").strip(),
        "rooms": request.GET.get("rooms", "1").strip(),
    }
    searched = any(data.values())
    errors = []
    results = []
    if request.method == "GET" and searched:
        try:
            check_in = datetime.strptime(data["check_in"], "%Y-%m-%d").date()
            check_out = datetime.strptime(data["check_out"], "%Y-%m-%d").date()
            guests = int(data["guests"])
            rooms_requested = int(data["rooms"])
        except (ValueError, TypeError):
            errors.append("Please enter valid check-in and check-out dates, guests, and rooms.")
        else:
            if check_in < timezone.localdate():
                errors.append("Check-in cannot be in the past. Please choose another date.")
            if check_out <= check_in:
                errors.append("Check-out must be after check-in.")
            if not 1 <= guests <= 32:
                errors.append("Guests must be between 1 and 32.")
            if not 1 <= rooms_requested <= 8:
                errors.append("Rooms must be between 1 and 8.")
            if not errors:
                room_types = (
                    Room.objects.filter(available=True)
                    .values("room_type")
                    .annotate(price=Min("price"))
                    .order_by("price", "room_type")
                )
                for item in room_types:
                    count = _room_availability(item["room_type"], check_in, check_out)
                    if count >= rooms_requested:
                        sample = (
                            Room.objects.filter(room_type__iexact=item["room_type"], available=True)
                            .order_by("price")
                            .first()
                        )
                        results.append({
                            "room_type": item["room_type"],
                            "price": item["price"],
                            "available_count": count,
                            "room": sample,
                        })
                if not results:
                    errors.append(
                        "Sorry, no room type has enough rooms for your selected dates. "
                        "Please change your dates or room count."
                    )
    return render(request, "availability_results.html", {
        "search": data,
        "searched": searched,
        "errors": errors,
        "results": results,
    })


def check_availability(request, room_id):
    room = get_object_or_404(Room, id=room_id)
    initial = {
        "check_in": request.GET.get("check_in", ""),
        "check_out": request.GET.get("check_out", ""),
        "guests": request.GET.get("guests", "2"),
    }
    form = AvailabilityForm(request.POST or None, initial=initial)
    available = None
    message = ""
    checked_in_str = ""
    checked_out_str = ""
    checked_guests = initial["guests"]

    if request.method == "POST":
        if form.is_valid():
            check_in = form.cleaned_data["check_in"]
            check_out = form.cleaned_data["check_out"]
            guests = form.cleaned_data["guests"]
            checked_in_str = check_in.strftime("%Y-%m-%d")
            checked_out_str = check_out.strftime("%Y-%m-%d")
            checked_guests = str(guests)

            if check_in < timezone.localdate():
                available = False
                message = "Check-in date cannot be in the past. Please choose new dates."
            elif check_out <= check_in:
                available = False
                message = "Check-out must be after check-in. Please try different dates."
            else:
                available_rooms = _room_availability(room.room_type, check_in, check_out)
                available = available_rooms >= 1
                if available:
                    message = (
                        f"Great news! {room.room_type} is available "
                        f"for your selected dates ({available_rooms} room(s) free)."
                    )
                else:
                    message = (
                        "Sorry, this room is not available for your selected "
                        "dates. Please try different dates."
                    )
        else:
            message = "Please check your dates and guest details, then try again."

    return render(request, "check_availability.html", {
        "room": room,
        "form": form,
        "available": available,
        "message": message,
        "checked_in_str": checked_in_str,
        "checked_out_str": checked_out_str,
        "checked_guests": checked_guests,
    })


@login_required(login_url="login")
def booking(request):
    """Collect guest details only after login and validating dates/availability."""
    def booking_context(*, room_type="", check_in="", check_out="", guests="2",
                        first_name=None, last_name=None, email=None, phone=None,
                        location=None, special_requests="", form_error="", rooms="1",
                        booking_token=""):
        profile_obj = CustomerProfile.objects.filter(user=request.user).first()
        default_phone = profile_obj.phone if profile_obj else ""
        default_location = profile_obj.address if profile_obj else ""
        return {
            "selected_room": room_type,
            "selected_check_in": check_in,
            "selected_check_out": check_out,
            "selected_guests": str(guests or "2"),
            "selected_rooms": str(rooms or "1"),
            "first_name": request.user.first_name if first_name is None else first_name,
            "last_name": request.user.last_name if last_name is None else last_name,
            "email": request.user.email if email is None else email,
            "user_email": request.user.email,
            "phone": default_phone if phone is None else phone,
            "location": default_location if location is None else location,
            "special_requests": special_requests,
            "form_error": form_error,
            "booking_token": booking_token or uuid.uuid4().hex,
        }

    if request.method == "GET":
        room_type = (request.GET.get("room") or request.GET.get("room_type") or "").strip()
        check_in_text = request.GET.get("check_in", "").strip()
        check_out_text = request.GET.get("check_out", "").strip()
        guests_text = request.GET.get("guests", "2")
        rooms_text = request.GET.get("rooms", "1")

        try:
            check_in = datetime.strptime(check_in_text, "%Y-%m-%d").date()
            check_out = datetime.strptime(check_out_text, "%Y-%m-%d").date()
            guests = int(guests_text)
            rooms_requested = int(rooms_text)
        except (ValueError, TypeError):
            messages.error(request, "Please select a room and check availability for valid dates first.")
            return redirect("rooms")

        if (
            not room_type
            or check_in < timezone.localdate()
            or check_out <= check_in
            or not 1 <= guests <= 32
            or not 1 <= rooms_requested <= 8
        ):
            messages.error(request, "Please select a room and valid future dates first.")
            return redirect("rooms")

        selected_room = Room.objects.filter(room_type__iexact=room_type, available=True).first()
        if not selected_room:
            messages.error(request, "This room type is currently unavailable. Please choose another room.")
            return redirect("rooms")

        if _room_availability(room_type, check_in, check_out) < rooms_requested:
            form = AvailabilityForm(initial={"check_in": check_in, "check_out": check_out, "guests": min(guests, 10)})
            return render(request, "check_availability.html", {
                "room": selected_room,
                "form": form,
                "available": False,
                "message": "Sorry, this room is not available for those dates. Please choose different dates.",
            })

        return render(request, "booking.html", booking_context(
            room_type=selected_room.room_type,
            check_in=check_in_text,
            check_out=check_out_text,
            guests=guests_text,
            rooms=rooms_text,
        ))

    room_type = (request.POST.get("room_type") or "").strip()
    check_in_text = request.POST.get("check_in", "").strip()
    check_out_text = request.POST.get("check_out", "").strip()
    first_name = request.POST.get("first_name", "").strip()
    last_name = request.POST.get("last_name", "").strip()
    email = request.POST.get("email", "").strip()
    phone = request.POST.get("phone", "").strip()
    location = request.POST.get("location", "").strip()
    special_requests = request.POST.get("special_requests", "").strip()
    guests_text = request.POST.get("guests", "2")
    rooms_text = request.POST.get("rooms", "1")
    booking_token = request.POST.get("booking_token", "").strip()

    # Duplicate-submit guard: if the same booking form token was already submitted,
    # reuse the created booking instead of creating a duplicate.
    submitted_tokens = request.session.get("_ds_submitted_booking_tokens", {})
    if booking_token and booking_token in submitted_tokens:
        existing_id = submitted_tokens[booking_token]
        existing_booking = Booking.objects.filter(id=existing_id, user=request.user).first()
        if existing_booking:
            request.session["booking_id"] = existing_booking.id
            if existing_booking.payment_status == "paid":
                return redirect("booking_confirmation_detail", booking_id=existing_booking.id)
            return redirect("payment_for_booking", booking_id=existing_booking.id)

    def show_booking_error(message):
        return render(request, "booking.html", booking_context(
            room_type=room_type, check_in=check_in_text, check_out=check_out_text,
            guests=guests_text, first_name=first_name, last_name=last_name,
            email=email, phone=phone, location=location, special_requests=special_requests,
            form_error=message, rooms=rooms_text, booking_token=booking_token,
        ))

    try:
        check_in = datetime.strptime(check_in_text, "%Y-%m-%d").date()
        check_out = datetime.strptime(check_out_text, "%Y-%m-%d").date()
        guests = int(guests_text)
        rooms_requested = int(rooms_text)
    except (ValueError, TypeError):
        return show_booking_error("Your dates or guest count are invalid. Please check them and try again.")

    if check_in < timezone.localdate() or check_out <= check_in:
        return show_booking_error("Check-in must be today or later, and check-out must be after check-in.")
    if not (1 <= guests <= 32):
        return show_booking_error("Guest count must be between 1 and 32.")
    if not (1 <= rooms_requested <= 8):
        return show_booking_error("Room count must be between 1 and 8.")
    if not all([room_type, first_name, last_name, email, phone, location]):
        return show_booking_error("Please complete all required guest details including your location.")

    selected_room = Room.objects.filter(room_type__iexact=room_type, available=True).first()
    if not selected_room:
        return show_booking_error("This room type is no longer available. Please choose another room.")

    if _room_availability(room_type, check_in, check_out) < rooms_requested:
        form = AvailabilityForm(initial={"check_in": check_in, "check_out": check_out, "guests": min(guests, 10)})
        return render(request, "check_availability.html", {
            "room": selected_room,
            "form": form,
            "available": False,
            "message": "Sorry, this room has just become unavailable for your selected dates. Please choose new dates.",
        })

    nights = (check_out - check_in).days
    room_charges = selected_room.price * nights * rooms_requested
    total_amount = room_charges + (room_charges * Decimal("0.10"))

    new_booking = Booking.objects.create(
        user=request.user,
        first_name=first_name,
        last_name=last_name,
        email=email,
        phone=phone,
        location=location,
        room_type=selected_room.room_type,
        check_in=check_in,
        check_out=check_out,
        guests=guests,
        rooms=rooms_requested,
        special_requests=special_requests,
        payment_method="card",
        payment_status="pending",
        booking_status="pending",
        total_amount=total_amount,
    )
    # Save customer location to profile if not already set
    profile_obj, _ = CustomerProfile.objects.get_or_create(user=request.user)
    updated_profile = False
    if location and not profile_obj.address:
        profile_obj.address = location
        updated_profile = True
    if phone and not profile_obj.phone:
        profile_obj.phone = phone
        updated_profile = True
    if updated_profile:
        profile_obj.save()

    request.session["booking_id"] = new_booking.id
    if booking_token:
        submitted_tokens[booking_token] = new_booking.id
        # Keep only the most recent 20 tokens to keep the session small
        if len(submitted_tokens) > 20:
            oldest_key = next(iter(submitted_tokens))
            submitted_tokens.pop(oldest_key, None)
        request.session["_ds_submitted_booking_tokens"] = submitted_tokens
        request.session.modified = True
    return redirect("payment")


@login_required(login_url="login")
def payment(request, booking_id=None):
    if booking_id is not None:
        resolved_booking_id = booking_id
        request.session["booking_id"] = booking_id
    else:
        resolved_booking_id = request.session.get("booking_id")

    if not resolved_booking_id:
        return redirect("my_bookings")

    booking_obj = get_object_or_404(Booking, id=resolved_booking_id, user=request.user)

    # Prevent duplicate payment when booking is already paid or cancelled/rejected
    if booking_obj.payment_status == "paid":
        messages.info(request, f"Booking #{booking_obj.id} has already been paid.")
        return redirect("booking_confirmation_detail", booking_id=booking_obj.id)

    if booking_obj.booking_status in ("cancelled", "rejected"):
        messages.error(request, f"Booking #{booking_obj.id} is {booking_obj.get_booking_status_display()} and cannot be paid.")
        return redirect("my_bookings")

    if request.method == "POST":
        method = request.POST.get("payment_method", "").strip().lower()
        if method not in ("upi", "card", "hotel"):
            messages.error(request, "Please select one of the three payment options: UPI, Card, or Pay at Hotel.")
            return redirect("payment_for_booking", booking_id=booking_obj.id)

        demo_outcome = request.POST.get("demo_outcome", "success").strip().lower()
        if demo_outcome not in ("success", "fail"):
            demo_outcome = "success"

        with transaction.atomic():
            booking_obj = get_object_or_404(
                Booking.objects.select_for_update(),
                id=resolved_booking_id,
                user=request.user,
            )

            # Double-submit guard inside atomic lock
            if booking_obj.payment_status == "paid":
                messages.info(request, f"Booking #{booking_obj.id} has already been paid.")
                return redirect("booking_confirmation_detail", booking_id=booking_obj.id)

            tx_id = f"DS-DEMO-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
            booking_obj.payment_method = method

            if method in ("upi", "card"):
                if demo_outcome == "fail":
                    booking_obj.payment_status = "failed"
                    booking_obj.save(update_fields=["payment_method", "payment_status"])
                    Payment.objects.create(
                        booking=booking_obj,
                        user=request.user,
                        payment_method=method,
                        amount=booking_obj.total_amount,
                        status="failed",
                        is_demo=True,
                        transaction_id=tx_id,
                        reference_note=f"Simulated DEMO {method.upper()} payment failed (no real money charged).",
                    )
                    messages.error(
                        request,
                        f"DEMO {method.upper()} payment failed. No real money was charged. You can retry payment anytime.",
                    )
                    request.session["booking_id"] = booking_obj.id
                    return redirect("payment_success_for_booking", booking_id=booking_obj.id)

                # Simulated DEMO success
                booking_obj.payment_status = "paid"
                if booking_obj.booking_status not in ("confirmed", "checked_in", "checked_out", "cancelled", "rejected"):
                    booking_obj.booking_status = "pending"
                booking_obj.save(update_fields=["payment_method", "payment_status", "booking_status"])
                Payment.objects.create(
                    booking=booking_obj,
                    user=request.user,
                    payment_method=method,
                    amount=booking_obj.total_amount,
                    status="paid",
                    is_demo=True,
                    transaction_id=tx_id,
                    reference_note=f"Simulated DEMO {method.upper()} payment successful (no real card/bank details stored).",
                )
            else:
                # Pay at Hotel — MUST stay Pending until hotel actually receives payment
                booking_obj.payment_status = "pending"
                if booking_obj.booking_status not in ("confirmed", "checked_in", "checked_out", "cancelled", "rejected"):
                    booking_obj.booking_status = "pending"
                booking_obj.save(update_fields=["payment_method", "payment_status", "booking_status"])

                existing_hotel_payment = Payment.objects.filter(
                    booking=booking_obj,
                    payment_method="hotel",
                    status="pending",
                ).first()
                if not existing_hotel_payment:
                    Payment.objects.create(
                        booking=booking_obj,
                        user=request.user,
                        payment_method="hotel",
                        amount=booking_obj.total_amount,
                        status="pending",
                        is_demo=True,
                        transaction_id=tx_id,
                        reference_note="Pending / Pay at Hotel (payment to be collected at reception).",
                    )

        request.session["booking_id"] = booking_obj.id

        if method == "hotel":
            notify_user(
                request.user,
                title=f"Booking Request Submitted (#{booking_obj.id}) — Pay at Hotel",
                message=(
                    f"Your {booking_obj.room_type} booking for "
                    f"{booking_obj.check_in.strftime('%d %b %Y')} to "
                    f"{booking_obj.check_out.strftime('%d %b %Y')} has been saved with payment status "
                    f"'Pending / Pay at Hotel'. It is awaiting admin confirmation and room assignment."
                ),
                booking=booking_obj,
            )
            messages.success(
                request,
                "Booking saved with Pay at Hotel! Payment status is Pending / Pay at Hotel until payment is received at reception.",
            )
            return redirect("booking_confirmation_detail", booking_id=booking_obj.id)

        notify_user(
            request.user,
            title=f"Booking Request Submitted (#{booking_obj.id})",
            message=(
                f"Your simulated DEMO {method.upper()} payment of ₹{booking_obj.total_amount:.2f} succeeded. "
                f"Your {booking_obj.room_type} booking for "
                f"{booking_obj.check_in.strftime('%d %b %Y')} to "
                f"{booking_obj.check_out.strftime('%d %b %Y')} is currently Pending "
                f"admin confirmation and room assignment."
            ),
            booking=booking_obj,
        )
        messages.success(
            request,
            f"DEMO {method.upper()} payment completed! Your booking is awaiting admin confirmation and room assignment.",
        )
        return redirect("payment_success_for_booking", booking_id=booking_obj.id)

    selected_room = Room.objects.filter(room_type__iexact=booking_obj.room_type).first()
    room_charges = Decimal("0.00")
    tax = Decimal("0.00")
    if selected_room:
        number_of_nights = (booking_obj.check_out - booking_obj.check_in).days
        room_charges = selected_room.price * booking_obj.rooms * number_of_nights
        tax = room_charges * Decimal("0.10")

    return render(request, "payment.html", {
        "booking": booking_obj,
        "room_charges": room_charges,
        "tax": tax,
        "total_amount": booking_obj.total_amount,
    })


@login_required(login_url="login")
def payment_success(request, booking_id=None):
    if booking_id is not None:
        resolved_booking_id = booking_id
        request.session["booking_id"] = booking_id
    else:
        resolved_booking_id = request.session.get("booking_id")

    if not resolved_booking_id:
        return redirect("my_bookings")

    booking_obj = get_object_or_404(
        Booking.objects.select_related("assigned_room"),
        id=resolved_booking_id,
        user=request.user,
    )
    payment_record = booking_obj.payments.order_by("-created_at").first()
    return _set_no_cache_headers(render(request, "payment_success.html", {
        "booking": booking_obj,
        "payment_record": payment_record,
    }))


@login_required(login_url="login")
def booking_confirmation(request):
    booking_id = request.session.get("booking_id")
    if not booking_id:
        return redirect("my_bookings")
    return booking_confirmation_detail(request, booking_id)


@login_required(login_url="login")
def booking_confirmation_detail(request, booking_id):
    booking_obj = get_object_or_404(
        Booking.objects.select_related("assigned_room"),
        id=booking_id,
        user=request.user,
    )
    request.session["booking_id"] = booking_obj.id
    payment_record = booking_obj.payments.order_by("-created_at").first()
    return _set_no_cache_headers(render(request, "booking_confirmation.html", {
        "booking": booking_obj,
        "payment_record": payment_record,
    }))


@login_required(login_url="login")
def my_bookings(request):
    bookings = (
        Booking.objects.select_related("assigned_room", "refund")
        .filter(user=request.user)
        .order_by("-created_at")
    )
    return _set_no_cache_headers(render(request, "my_bookings.html", {"bookings": bookings}))


@login_required(login_url="login")
@require_POST
def check_in_booking(request, booking_id):
    booking_obj = get_object_or_404(
        Booking.objects.select_related("assigned_room"),
        id=booking_id,
        user=request.user,
    )

    if booking_obj.booking_status == "checked_in":
        messages.info(request, "You have already checked in to this booking.")
        return redirect("my_bookings")

    if not booking_obj.can_check_in:
        messages.error(
            request,
            "Check-in is only available after the admin confirms your booking "
            "and assigns a room number.",
        )
        return redirect("my_bookings")

    booking_obj.booking_status = "checked_in"
    booking_obj.checked_in_at = timezone.now()
    booking_obj.save()

    notify_user(
        request.user,
        title=f"Checked In — Room {booking_obj.assigned_room.room_number}",
        message=(
            f"Welcome to DreamStay! You have checked in to Room "
            f"{booking_obj.assigned_room.room_number} ({booking_obj.room_type}) "
            f"for Booking #{booking_obj.id}. You can now order food directly to your room."
        ),
        booking=booking_obj,
    )
    messages.success(
        request,
        f"Check-in successful! Welcome to Room {booking_obj.assigned_room.room_number}.",
    )
    return redirect("my_bookings")


@login_required(login_url="login")
def cancel_booking(request, booking_id):
    booking_obj = get_object_or_404(Booking, id=booking_id, user=request.user)

    if request.method == "POST":
        with transaction.atomic():
            booking_obj = get_object_or_404(
                Booking.objects.select_for_update(),
                id=booking_id,
                user=request.user,
            )
            if booking_obj.booking_status == "cancelled":
                messages.info(request, "This booking is already cancelled.")
                return redirect("my_bookings")
            if booking_obj.booking_status in ("checked_in", "checked_out", "rejected"):
                messages.error(
                    request,
                    f"Cannot cancel a booking with status '{booking_obj.get_booking_status_display()}'.",
                )
                return redirect("my_bookings")

            was_paid = booking_obj.payment_status == "paid"
            if was_paid:
                BookingRefund.objects.get_or_create(
                    booking=booking_obj,
                    defaults={
                        "amount": booking_obj.total_amount,
                        "status": "pending",
                        "reason": "Booking cancelled by customer",
                    },
                )

            booking_obj.booking_status = "cancelled"
            booking_obj.assigned_room = None
            booking_obj.save(update_fields=["booking_status", "assigned_room"])

        if was_paid:
            notify_user(
                request.user,
                title=f"Booking #{booking_obj.id} Cancelled — Refund Requested",
                message=(
                    f"Your {booking_obj.room_type} booking (#{booking_obj.id}) has been cancelled. "
                    f"A refund request for ₹{booking_obj.total_amount:.2f} has been submitted for admin review."
                ),
                booking=booking_obj,
            )
            messages.success(
                request,
                "Your booking has been cancelled and a refund request has been created for admin review.",
            )
            return redirect("refund_status", booking_id=booking_obj.id)

        notify_user(
            request.user,
            title=f"Booking #{booking_obj.id} Cancelled",
            message=(
                f"Your {booking_obj.room_type} booking (#{booking_obj.id}) has been cancelled. "
                f"No refund is due because payment was not completed."
            ),
            booking=booking_obj,
        )
        messages.success(
            request,
            "Your booking has been cancelled. No refund is due because payment was not completed.",
        )
        return redirect("my_bookings")

    return render(request, "cancel_booking.html", {"booking": booking_obj})


@login_required(login_url="login")
def refund_status(request, booking_id):
    """Show the signed-in guest the current refund status for their booking."""
    refund = get_object_or_404(
        BookingRefund.objects.select_related("booking"),
        booking_id=booking_id,
        booking__user=request.user,
    )
    live_token = signing.dumps(
        {"booking_id": refund.booking_id, "refund_id": refund.pk},
        salt="dreamstay-refund-status-v1",
    )
    return render(request, "refund_status.html", {
        "refund": refund,
        "refund_live_token": live_token,
    })


@require_GET
def refund_status_live(request, booking_id):
    """Return minimal live refund details using a signed, read-only page token."""
    token = request.GET.get("token", "")
    try:
        payload = signing.loads(
            token,
            salt="dreamstay-refund-status-v1",
            max_age=60 * 60 * 24 * 14,
        )
    except signing.BadSignature:
        return JsonResponse({"error": "Invalid or expired refund status link."}, status=403)

    if (not isinstance(payload, dict) or payload.get("booking_id") != booking_id or not payload.get("refund_id")):
        return JsonResponse({"error": "Invalid refund status link."}, status=403)

    refund = get_object_or_404(
        BookingRefund.objects.select_related("booking"),
        pk=payload["refund_id"],
        booking_id=booking_id,
    )

    processed_at_display = ""
    if refund.processed_at:
        processed_at_display = timezone.localtime(refund.processed_at).strftime("%d %b %Y, %I:%M %p")

    response = JsonResponse({
        "status": refund.status,
        "status_display": refund.get_status_display(),
        "amount": str(refund.amount),
        "transaction_reference": refund.transaction_reference or "",
        "rejection_reason": refund.rejection_reason or "",
        "processed_at_display": processed_at_display,
    })
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response


# =====================================================
# CUSTOMER DASHBOARD, PROFILE & NOTIFICATIONS
# =====================================================

@login_required(login_url="login")
def dashboard(request):
    if request.user.is_staff or request.user.is_superuser:
        return redirect("admin_dashboard")

    bookings = list(
        Booking.objects.select_related("assigned_room", "refund")
        .filter(user=request.user)
        .order_by("-created_at")
    )
    total_bookings = len(bookings)
    pending_bookings = sum(1 for b in bookings if b.booking_status == "pending")
    confirmed_bookings = sum(1 for b in bookings if b.booking_status in ("confirmed", "checked_in"))
    cancelled_bookings = sum(1 for b in bookings if b.booking_status == "cancelled")
    completed_bookings = sum(1 for b in bookings if b.booking_status == "checked_out")
    rejected_bookings = sum(1 for b in bookings if b.booking_status == "rejected")
    active_bookings = sum(1 for b in bookings if b.booking_status in ("pending", "confirmed", "checked_in"))
    recent_booking = bookings[0] if bookings else None

    orders = list(
        FoodOrder.objects.filter(user=request.user)
        .select_related("booking", "booking__assigned_room")
        .prefetch_related("items__food")
        .order_by("-order_date")
    )
    total_orders = len(orders)
    recent_order = orders[0] if orders else None

    transport_bookings = list(
        TransportBooking.objects.filter(user=request.user).order_by("-created_at")
    )
    total_transport = len(transport_bookings)

    # Combined service history (room bookings + food orders + airport/van transport)
    service_history = []
    for b in bookings:
        service_history.append({
            "type": "Room Booking",
            "icon": "fa-bed",
            "ref": f"Booking #{b.id}",
            "title": b.room_type + (f" · Room {b.assigned_room.room_number}" if b.assigned_room else ""),
            "details": f"{b.check_in.strftime('%d %b %Y')} – {b.check_out.strftime('%d %b %Y')} · {b.guests} guest(s)",
            "status": b.get_booking_status_display(),
            "status_key": b.booking_status,
            "date": b.created_at,
            "amount": b.total_amount,
            "url": reverse("booking_confirmation_detail", args=[b.id]),
        })
    for o in orders:
        service_history.append({
            "type": "Food Order",
            "icon": "fa-utensils",
            "ref": f"Order #{o.id}",
            "title": f"Room Delivery · Room {o.room_number or 'N/A'}",
            "details": f"{o.items.count()} item(s) · Payment: {o.payment_status}",
            "status": o.status,
            "status_key": o.status.lower().replace(" ", "-"),
            "date": o.order_date,
            "amount": o.total_amount,
            "url": reverse("order_detail", args=[o.id]),
        })
    for t in transport_bookings:
        service_history.append({
            "type": "Transport",
            "icon": "fa-van-shuttle",
            "ref": f"Ride #{t.id}",
            "title": f"{t.service_type} ({t.vehicle})",
            "details": f"{t.pickup_location} → {t.drop_location} · {t.travel_date.strftime('%d %b %Y')} {t.travel_time.strftime('%I:%M %p')}",
            "status": t.status,
            "status_key": t.status.lower(),
            "date": t.created_at,
            "amount": None,
            "url": reverse("airport_van_booking"),
        })
    service_history.sort(key=lambda item: item["date"], reverse=True)

    notifications = Notification.objects.filter(user=request.user)[:5]
    unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
    profile_obj, _ = CustomerProfile.objects.get_or_create(user=request.user)

    return _set_no_cache_headers(render(request, "dashboard.html", {
        "total_bookings": total_bookings,
        "pending_bookings": pending_bookings,
        "confirmed_bookings": confirmed_bookings,
        "cancelled_bookings": cancelled_bookings,
        "completed_bookings": completed_bookings,
        "rejected_bookings": rejected_bookings,
        "active_bookings": active_bookings,
        "total_orders": total_orders,
        "total_transport": total_transport,
        "bookings": bookings,
        "orders": orders,
        "transport_bookings": transport_bookings,
        "service_history": service_history,
        "recent_booking": recent_booking,
        "recent_order": recent_order,
        "notifications": notifications,
        "unread_count": unread_count,
        "profile": profile_obj,
    }))


@login_required(login_url="login")
def profile(request):
    profile_obj, _ = CustomerProfile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        action = request.POST.get("action", "update_profile")

        if action == "change_password":
            current_password = request.POST.get("current_password", "")
            new_password = request.POST.get("new_password", "")
            confirm_password = request.POST.get("confirm_password", "")

            if not request.user.check_password(current_password):
                messages.error(request, "Current password is incorrect.")
            elif len(new_password) < 6:
                messages.error(request, "New password must be at least 6 characters long.")
            elif new_password != confirm_password:
                messages.error(request, "New passwords do not match.")
            else:
                request.user.set_password(new_password)
                request.user.save()
                update_session_auth_hash(request, request.user)
                messages.success(request, "Your password has been updated successfully.")
            return redirect("profile")

        first_name = request.POST.get("first_name", "").strip()
        last_name = request.POST.get("last_name", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()
        address = request.POST.get("address", "").strip()

        if not first_name or not email:
            messages.error(request, "First name and email address are required.")
            return redirect("profile")

        if (
            User.objects.filter(email__iexact=email)
            .exclude(pk=request.user.pk)
            .exists()
        ):
            messages.error(request, "That email address is already registered to another account.")
            return redirect("profile")

        request.user.first_name = first_name
        request.user.last_name = last_name
        request.user.email = email
        request.user.save()

        profile_obj.phone = phone
        profile_obj.address = address
        profile_obj.save()

        messages.success(request, "Profile updated successfully.")
        return redirect("profile")

    booking_count = Booking.objects.filter(user=request.user).count()
    order_count = FoodOrder.objects.filter(user=request.user).count()
    return render(request, "profile.html", {
        "profile": profile_obj,
        "booking_count": booking_count,
        "order_count": order_count,
    })


@login_required(login_url="login")
def notifications_view(request):
    user_notifications = (
        Notification.objects.select_related("booking", "booking__assigned_room", "food_order")
        .filter(user=request.user)
        .order_by("-created_at")
    )
    unread_count = user_notifications.filter(is_read=False).count()
    return render(request, "notifications.html", {
        "notifications": user_notifications,
        "unread_count": unread_count,
    })


@login_required(login_url="login")
@require_POST
def mark_notification_read(request, notification_id):
    notif = get_object_or_404(Notification, id=notification_id, user=request.user)
    notif.is_read = True
    notif.save()
    return redirect("notifications")


@login_required(login_url="login")
@require_POST
def mark_all_notifications_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    messages.success(request, "All notifications marked as read.")
    return redirect("notifications")


# =====================================================
# CONTACT
# =====================================================

def contact(request):
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        email = request.POST.get("email", "").strip()
        subject = request.POST.get("subject", "").strip()
        message = request.POST.get("message", "").strip()

        if not name or not email or not message:
            messages.error(request, "Please fill in your name, email and message.")
            return render(request, "contact.html")

        ContactMessage.objects.create(
            name=name,
            email=email,
            subject=subject,
            message=message,
        )
        messages.success(request, "Your message has been sent successfully!")
        return render(request, "contact.html")

    return render(request, "contact.html")


# =====================================================
# AUTHENTICATION (REGISTER / LOGIN / LOGOUT)
# =====================================================

def register(request):
    if request.user.is_authenticated:
        if request.user.is_staff or request.user.is_superuser:
            return redirect("admin_dashboard")
        return redirect("dashboard")

    form_data = {}
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        username = request.POST.get("username", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()
        password = request.POST.get("password", "")
        confirm_password = request.POST.get("confirm_password", "")

        form_data = {
            "name": name,
            "username": username,
            "email": email,
            "phone": phone,
        }

        if not name or not username or not email or not password or not confirm_password:
            messages.error(request, "Please fill in all required fields.")
            return render(request, "register.html", {"form_data": form_data, "is_fresh_get": False})

        if " " in username or len(username) < 3:
            messages.error(request, "Username must be at least 3 characters with no spaces.")
            return render(request, "register.html", {"form_data": form_data, "is_fresh_get": False})

        if len(password) < 6:
            messages.error(request, "Password must be at least 6 characters long.")
            return render(request, "register.html", {"form_data": form_data, "is_fresh_get": False})

        if password != confirm_password:
            messages.error(request, "Passwords do not match.")
            return render(request, "register.html", {"form_data": form_data, "is_fresh_get": False})

        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, "That username is already taken. Please choose another unique username.")
            return render(request, "register.html", {"form_data": form_data, "is_fresh_get": False})

        if User.objects.filter(email__iexact=email).exists():
            messages.error(request, "Email address is already registered. Please log in or use a different email.")
            return render(request, "register.html", {"form_data": form_data, "is_fresh_get": False})

        name_parts = name.split(None, 1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else ""

        user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
        )
        CustomerProfile.objects.create(user=user, phone=phone)

        messages.success(
            request,
            "Account created successfully! Please log in with your username and password.",
        )
        return redirect("login")

    response = render(request, "register.html", {"form_data": {}, "is_fresh_get": True})
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    return response


def user_login(request):
    """Customer login portal — isolated session, accessible even while Admin is logged in."""
    if request.GET.get("role") == "admin":
        return redirect("admin_login")

    customer_user = getattr(request, "customer_user", request.user)
    next_url = request.GET.get("next") or request.POST.get("next") or ""
    identifier_value = ""

    if request.method == "POST":
        identifier = (request.POST.get("username") or request.POST.get("email") or "").strip()
        password = request.POST.get("password", "")
        remember = request.POST.get("remember")
        identifier_value = identifier

        if not identifier or not password:
            messages.error(request, "Please enter your username (or email) and password.")
            return render(request, "login.html", {
                "username": identifier_value,
                "next": next_url,
                "customer_already_logged_in": customer_user.is_authenticated,
            })

        user_obj = User.objects.filter(username__iexact=identifier).first()
        if not user_obj:
            user_obj = User.objects.filter(email__iexact=identifier).first()

        user = None
        if user_obj:
            user = authenticate(request, username=user_obj.username, password=password)

        if user is not None:
            if not user.is_active:
                messages.error(request, "Your account is inactive. Please contact hotel support.")
                return render(request, "login.html", {
                    "username": identifier_value,
                    "next": next_url,
                    "customer_already_logged_in": customer_user.is_authenticated,
                })

            if user.is_staff or user.is_superuser:
                messages.info(
                    request,
                    "This is the Customer Login page. Please use Admin Login to access the Admin Dashboard.",
                )
                return redirect("admin_login")

            login_customer(request, user)
            if remember:
                request.session.set_expiry(60 * 60 * 24 * 14)  # 14 days
            else:
                request.session.set_expiry(60 * 60 * 24 * 7)   # 7 days active session

            messages.success(
                request,
                f"Welcome back, {user.first_name or user.username}!",
            )

            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                return redirect(next_url)

            return redirect("dashboard")
        else:
            messages.error(request, "Invalid username/email or password.")

    return render(request, "login.html", {
        "username": identifier_value,
        "next": next_url,
        "customer_already_logged_in": customer_user.is_authenticated,
    })


def admin_login(request):
    """Dedicated Admin login portal — isolated session, accessible even while Customer is logged in."""
    admin_user = getattr(request, "admin_user", None)
    admin_already_logged_in = bool(admin_user and admin_user.is_authenticated)
    next_url = request.GET.get("next") or request.POST.get("next") or ""
    username_value = ""

    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password", "")
        remember = request.POST.get("remember")
        username_value = username

        if not username or not password:
            messages.error(request, "Please enter your admin username and password.")
            return render(request, "admin_login.html", {
                "username": username_value,
                "next": next_url,
                "admin_already_logged_in": admin_already_logged_in,
                "current_admin_user": admin_user,
            })

        user_obj = User.objects.filter(username__iexact=username).first()
        user = None
        if user_obj:
            user = authenticate(request, username=user_obj.username, password=password)

        if user is None:
            messages.error(request, "Invalid administrator credentials.")
            return render(request, "admin_login.html", {
                "username": username_value,
                "next": next_url,
                "admin_already_logged_in": admin_already_logged_in,
                "current_admin_user": admin_user,
            })

        if not user.is_active:
            messages.error(request, "This administrator account is inactive.")
            return render(request, "admin_login.html", {
                "username": username_value,
                "next": next_url,
                "admin_already_logged_in": admin_already_logged_in,
                "current_admin_user": admin_user,
            })

        if not (user.is_staff or user.is_superuser):
            messages.error(
                request,
                "Access denied. Customer accounts cannot log in to the Admin Portal. Please use Customer Login.",
            )
            return render(request, "admin_login.html", {
                "username": username_value,
                "next": next_url,
                "admin_already_logged_in": admin_already_logged_in,
                "current_admin_user": admin_user,
            })

        login_admin(request, user)
        if remember:
            request.session.set_expiry(60 * 60 * 24 * 14)
        else:
            request.session.set_expiry(60 * 60 * 24 * 7)

        messages.success(
            request,
            f"Welcome to the DreamStay Admin Dashboard, {user.first_name or user.username}!",
        )

        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
            return redirect(next_url)

        return redirect("admin_dashboard")

    return render(request, "admin_login.html", {
        "username": username_value,
        "next": next_url,
        "admin_already_logged_in": admin_already_logged_in,
        "current_admin_user": admin_user,
    })


def user_logout(request):
    """Log out ONLY the customer session; keep Admin session intact."""
    logout_customer(request)
    messages.success(request, "You have been logged out successfully.")
    return redirect("home")


def admin_logout(request):
    """Log out ONLY the admin session; keep Customer session & booking state intact."""
    logout_admin(request)
    messages.success(request, "Admin logged out successfully.")
    return redirect("home")


def go_to_website(request):
    """Return from Admin to the exact customer-facing page where the user left off,
    without logging out the Admin or Customer."""
    last_url = request.session.get(CUSTOMER_LAST_URL_KEY, "")
    if is_safe_customer_return_url(last_url, request):
        return redirect(last_url)
    return redirect("home")


# =====================================================
# RESTAURANT / FOOD ORDERING & ROOM DELIVERY
# =====================================================

def restaurant(request):
    foods = FoodItem.objects.filter(available=True).select_related("category")
    categories = (
        FoodItem.objects.filter(available=True)
        .values("category_id", "category__name")
        .distinct()
        .order_by("category__name")
    )

    cart_data = request.session.get("cart", {})
    total_quantity = sum(int(q) for q in cart_data.values())
    total_amount = Decimal("0.00")

    for food in foods:
        food.cart_quantity = int(cart_data.get(str(food.id), 0))
        total_amount += food.price * food.cart_quantity

    active_room_booking = None
    if request.user.is_authenticated:
        active_room_booking = get_active_room_bookings(request.user).first()

    return render(request, "restaurant.html", {
        "foods": foods,
        "categories": categories,
        "cart": cart_data,
        "total_quantity": total_quantity,
        "total_amount": total_amount,
        "active_room_booking": active_room_booking,
    })


def add_to_cart(request, food_id):
    get_object_or_404(FoodItem, id=food_id, available=True)
    cart_data = request.session.get("cart", {})
    key = str(food_id)
    cart_data[key] = int(cart_data.get(key, 0)) + 1
    request.session["cart"] = cart_data
    request.session.modified = True

    if request.POST.get("next") == "cart":
        return redirect("cart")
    return redirect("restaurant")


def decrease_cart(request, food_id):
    cart_data = request.session.get("cart", {})
    key = str(food_id)
    if key in cart_data:
        if cart_data[key] > 1:
            cart_data[key] -= 1
        else:
            del cart_data[key]
    request.session["cart"] = cart_data
    request.session.modified = True

    if request.POST.get("next") == "cart":
        return redirect("cart")
    return redirect("restaurant")


def remove_from_cart(request, food_id):
    cart_data = request.session.get("cart", {})
    key = str(food_id)
    if key in cart_data:
        del cart_data[key]
    request.session["cart"] = cart_data
    request.session.modified = True
    return redirect("cart")


def cart(request):
    cart_data = request.session.get("cart", {})
    cart_items = []
    total = Decimal("0.00")

    for food_id, quantity in cart_data.items():
        food = FoodItem.objects.filter(id=food_id).first()
        if not food:
            continue
        qty = int(quantity)
        item_total = food.price * qty
        cart_items.append({
            "food": food,
            "quantity": qty,
            "item_total": item_total,
        })
        total += item_total

    active_room_booking = None
    if request.user.is_authenticated:
        active_room_booking = get_active_room_bookings(request.user).first()

    return render(request, "cart.html", {
        "cart_items": cart_items,
        "total": total,
        "active_room_booking": active_room_booking,
    })


@login_required(login_url="login")
def checkout(request):
    cart_data = request.session.get("cart", {})
    if not cart_data:
        messages.info(request, "Your cart is empty. Add food items from our restaurant first.")
        return redirect("restaurant")

    cart_items = []
    total = Decimal("0.00")
    for food_id, quantity in cart_data.items():
        food = get_object_or_404(FoodItem, id=food_id)
        qty = int(quantity)
        item_total = food.price * qty
        cart_items.append({
            "food": food,
            "quantity": qty,
            "item_total": item_total,
        })
        total += item_total

    active_bookings = list(get_active_room_bookings(request.user))
    default_name = f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username
    default_phone = get_user_phone(request.user)
    if active_bookings and not default_phone:
        default_phone = active_bookings[0].phone

    return render(request, "checkout.html", {
        "cart_items": cart_items,
        "total": total,
        "active_bookings": active_bookings,
        "has_active_room": bool(active_bookings),
        "default_name": default_name,
        "default_phone": default_phone,
    })


@login_required(login_url="login")
@require_POST
def place_order(request):
    cart_data = request.session.get("cart", {})
    if not cart_data:
        messages.error(request, "Your cart is empty.")
        return redirect("restaurant")

    booking_id = request.POST.get("booking_id", "").strip()
    phone = request.POST.get("phone", "").strip()
    instructions = request.POST.get("instructions", "").strip()

    active_bookings = get_active_room_bookings(request.user)
    if booking_id:
        active_booking = active_bookings.filter(id=booking_id).first()
    else:
        active_booking = active_bookings.first()

    if not active_booking or not active_booking.assigned_room:
        messages.error(
            request,
            "Room-delivery food orders require a confirmed hotel booking with an assigned room number. "
            "Please wait for admin confirmation and room assignment in My Bookings.",
        )
        return redirect("checkout")

    if not phone:
        phone = active_booking.phone or get_user_phone(request.user)

    total_amount = Decimal("0.00")
    order_lines = []
    for food_id, quantity in cart_data.items():
        food = get_object_or_404(FoodItem, id=food_id)
        qty = int(quantity)
        if qty <= 0:
            continue
        total_amount += food.price * qty
        order_lines.append((food, qty, food.price))

    if not order_lines:
        messages.error(request, "No valid food items found in your cart.")
        return redirect("restaurant")

    with transaction.atomic():
        order = FoodOrder.objects.create(
            user=request.user,
            booking=active_booking,
            phone=phone,
            room_number=active_booking.assigned_room.room_number,
            instructions=instructions,
            total_amount=total_amount,
            status="Pending",
            payment_status="Pending",
        )
        for food, qty, price in order_lines:
            OrderItem.objects.create(
                order=order,
                food=food,
                quantity=qty,
                price=price,
            )

    request.session["cart"] = {}
    request.session["food_order_id"] = order.id
    request.session.modified = True

    notify_user(
        request.user,
        title=f"Food Order #{order.id} Placed",
        message=(
            f"Your food order #{order.id} (Total: ₹{order.total_amount:.2f}) has been received "
            f"for delivery to Room {order.room_number} ({active_booking.room_type})."
        ),
        booking=active_booking,
        food_order=order,
    )

    return redirect("food_payment", order_id=order.id)


@login_required(login_url="login")
def my_orders(request):
    orders = (
        FoodOrder.objects.filter(user=request.user)
        .select_related("booking", "booking__assigned_room")
        .prefetch_related("items__food")
        .order_by("-order_date")
    )
    return render(request, "my_orders.html", {"orders": orders})


@login_required(login_url="login")
def order_detail(request, order_id):
    order = get_object_or_404(
        FoodOrder.objects.select_related("booking", "booking__assigned_room").prefetch_related("items__food"),
        id=order_id,
        user=request.user,
    )
    return render(request, "order_detail.html", {
        "order": order,
        "status_description": food_status_description(order.status),
    })


@require_GET
def food_order_status(request, order_id):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Login required"}, status=401)
    order = get_object_or_404(FoodOrder, id=order_id, user=request.user)
    return JsonResponse({
        "status": order.status,
        "payment_status": order.payment_status,
        "status_message": food_status_description(order.status),
    })


@login_required(login_url="login")
def food_payment(request, order_id):
    order = get_object_or_404(
        FoodOrder.objects.select_related("booking", "booking__assigned_room"),
        id=order_id,
        user=request.user,
    )

    if order.status == "Cancelled":
        messages.error(request, "This food order has been cancelled and cannot be paid.")
        return redirect("my_orders")

    if order.payment_status == "Paid":
        return redirect("food_payment_success", order_id=order.id)

    if request.method == "POST":
        payment_method = request.POST.get("payment_method", "").strip()
        if payment_method not in ("UPI", "Card", "Cash"):
            messages.error(request, "Please select a valid payment method.")
            return redirect("food_payment", order_id=order.id)

        order.payment_method = payment_method
        order.payment_status = "Paid" if payment_method in ("UPI", "Card") else "Pending"
        order.save()

        return redirect("food_payment_success", order_id=order.id)

    order_items = order.items.select_related("food").all()
    return render(request, "food_payment.html", {
        "order": order,
        "order_items": order_items,
        "total_amount": order.total_amount,
    })


@login_required(login_url="login")
def food_payment_success(request, order_id):
    order = get_object_or_404(
        FoodOrder.objects.select_related("booking", "booking__assigned_room"),
        id=order_id,
        user=request.user,
    )
    return render(request, "food_payment_success.html", {
        "order": order,
        "payment_method": order.payment_method,
    })


# =====================================================
# TRANSPORT BOOKING
# =====================================================

def airport_van_booking(request):
    valid_services = {choice[0] for choice in TransportBooking.SERVICE_CHOICES}
    valid_vehicles = {choice[0] for choice in TransportBooking.VEHICLE_CHOICES}
    today_str = timezone.localdate().strftime("%Y-%m-%d")

    default_data = {
        "name": "",
        "email": "",
        "phone": "",
        "service_type": "",
        "pickup_location": "",
        "drop_location": "",
        "travel_date": "",
        "travel_time": "",
        "vehicle": "Van",
        "passengers": "1",
        "notes": "",
    }
    if request.user.is_authenticated:
        default_data["name"] = f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username
        default_data["email"] = request.user.email or ""
        default_data["phone"] = get_user_phone(request.user)

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()
        service_type = request.POST.get("service_type", "").strip()
        pickup_location = request.POST.get("pickup_location", "").strip()
        drop_location = request.POST.get("drop_location", "").strip()
        travel_date_text = request.POST.get("travel_date", "").strip()
        travel_time_text = request.POST.get("travel_time", "").strip()
        vehicle = request.POST.get("vehicle", "").strip()
        passengers_text = request.POST.get("passengers", "1").strip()
        notes = request.POST.get("notes", "").strip()

        form_data = {
            "name": name,
            "email": email,
            "phone": phone,
            "service_type": service_type,
            "pickup_location": pickup_location,
            "drop_location": drop_location,
            "travel_date": travel_date_text,
            "travel_time": travel_time_text,
            "vehicle": vehicle,
            "passengers": passengers_text,
            "notes": notes,
        }

        if not all([name, email, phone, service_type, pickup_location, drop_location, travel_date_text, travel_time_text, vehicle]):
            messages.error(request, "Please fill in all required transportation booking details.")
            return render(request, "airport_van_booking.html", {
                "form_data": form_data,
                "service_choices": TransportBooking.SERVICE_CHOICES,
                "today_str": today_str,
            })

        if service_type not in valid_services:
            messages.error(request, "Please select a valid transportation service.")
            return render(request, "airport_van_booking.html", {
                "form_data": form_data,
                "service_choices": TransportBooking.SERVICE_CHOICES,
                "today_str": today_str,
            })

        if vehicle not in valid_vehicles:
            messages.error(request, "Please select a valid vehicle type (Sedan, SUV, or Van).")
            return render(request, "airport_van_booking.html", {
                "form_data": form_data,
                "service_choices": TransportBooking.SERVICE_CHOICES,
                "today_str": today_str,
            })

        try:
            travel_date = datetime.strptime(travel_date_text, "%Y-%m-%d").date()
            travel_time = datetime.strptime(travel_time_text, "%H:%M").time()
            passengers = int(passengers_text)
        except (ValueError, TypeError):
            messages.error(request, "Please enter a valid travel date, time, and passenger count.")
            return render(request, "airport_van_booking.html", {
                "form_data": form_data,
                "service_choices": TransportBooking.SERVICE_CHOICES,
                "today_str": today_str,
            })

        if travel_date < timezone.localdate():
            messages.error(request, "Travel date cannot be in the past.")
            return render(request, "airport_van_booking.html", {
                "form_data": form_data,
                "service_choices": TransportBooking.SERVICE_CHOICES,
                "today_str": today_str,
            })

        if not (1 <= passengers <= 15):
            messages.error(request, "Passenger count must be between 1 and 15.")
            return render(request, "airport_van_booking.html", {
                "form_data": form_data,
                "service_choices": TransportBooking.SERVICE_CHOICES,
                "today_str": today_str,
            })

        booking_obj = TransportBooking.objects.create(
            user=request.user if request.user.is_authenticated else None,
            name=name,
            email=email,
            phone=phone,
            service_type=service_type,
            pickup_location=pickup_location,
            drop_location=drop_location,
            travel_date=travel_date,
            travel_time=travel_time,
            vehicle=vehicle,
            passengers=passengers,
            notes=notes,
            status="Pending",
        )

        if request.user.is_authenticated:
            notify_user(
                request.user,
                title=f"Transport Request Submitted (#{booking_obj.id})",
                message=(
                    f"Your {booking_obj.service_type} ({booking_obj.vehicle}) request from "
                    f"{booking_obj.pickup_location} to {booking_obj.drop_location} on "
                    f"{booking_obj.travel_date.strftime('%d %b %Y')} at {booking_obj.travel_time.strftime('%I:%M %p')} "
                    f"is currently Pending admin confirmation."
                ),
            )

        return render(request, "transport_success.html", {"booking": booking_obj})

    return render(request, "airport_van_booking.html", {
        "form_data": default_data,
        "service_choices": TransportBooking.SERVICE_CHOICES,
        "today_str": today_str,
    })


# =====================================================
# HOTEL REVIEWS
# =====================================================

def reviews(request):
    review_list = Review.objects.select_related("user").order_by("-created_at")
    return render(request, "reviews.html", {"reviews": review_list})


def add_review(request):
    if not request.user.is_authenticated:
        return redirect("login")

    if request.method == "POST":
        rating = request.POST.get("rating")
        review_text = request.POST.get("review", "").strip()

        if rating and review_text:
            Review.objects.create(
                user=request.user,
                rating=rating,
                review=review_text,
            )
            messages.success(request, "Thank you! Your review has been submitted.")
            return redirect("reviews")

        messages.error(request, "Please provide a rating and write a review.")

    return redirect("reviews")


# =====================================================
# ADMIN DASHBOARD, BOOKING & FOOD MANAGEMENT
# =====================================================

@admin_required
def admin_dashboard(request):
    year = timezone.now().year
    active_tab = request.GET.get("tab", "overview")

    bookings_qs = (
        Booking.objects.select_related("user", "assigned_room")
        .order_by("-created_at")
    )
    orders_qs = (
        FoodOrder.objects.select_related("user", "booking", "booking__assigned_room")
        .prefetch_related("items__food")
        .order_by("-order_date")
    )
    transport = TransportBooking.objects.all()

    paid_bookings = bookings_qs.filter(payment_status="paid")
    paid_food = orders_qs.filter(payment_status="Paid")

    total_room_revenue = paid_bookings.aggregate(total=Sum("total_amount"))["total"] or Decimal("0.00")
    total_food_revenue = paid_food.aggregate(total=Sum("total_amount"))["total"] or Decimal("0.00")

    monthly_booking_rows = (
        paid_bookings.filter(created_at__year=year)
        .values("created_at__month")
        .annotate(total=Sum("total_amount"), count=Count("id"))
    )
    monthly_food_rows = (
        paid_food.filter(order_date__year=year)
        .values("order_date__month")
        .annotate(total=Sum("total_amount"), count=Count("id"))
    )

    booking_map = {row["created_at__month"]: row for row in monthly_booking_rows}
    food_map = {row["order_date__month"]: row for row in monthly_food_rows}
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    monthly_report = []
    for month_number, month_name in enumerate(month_names, start=1):
        room_total = booking_map.get(month_number, {}).get("total") or Decimal("0.00")
        food_total = food_map.get(month_number, {}).get("total") or Decimal("0.00")
        monthly_report.append({
            "name": month_name,
            "room_revenue": room_total,
            "food_revenue": food_total,
            "total": room_total + food_total,
            "bookings": booking_map.get(month_number, {}).get("count", 0),
            "food_orders": food_map.get(month_number, {}).get("count", 0),
        })

    max_monthly = max((row["total"] for row in monthly_report), default=Decimal("0.00"))
    for row in monthly_report:
        row["bar_width"] = float((row["total"] / max_monthly) * 100) if max_monthly else 0

    all_bookings = list(bookings_qs)
    for b in all_bookings:
        if b.booking_status in ("pending", "confirmed"):
            b.available_rooms = list(get_available_rooms_for_booking(b))
        else:
            b.available_rooms = []

    customers = (
        User.objects.filter(is_staff=False, is_superuser=False)
        .select_related("profile")
        .annotate(
            booking_count=Count("booking", distinct=True),
            order_count=Count("foodorder", distinct=True),
        )
        .order_by("-date_joined")
    )

    recent_notifications = (
        Notification.objects.select_related("user", "booking", "food_order")
        .order_by("-created_at")[:30]
    )

    all_rooms = Room.objects.select_related("hotel").order_by("room_number")
    all_refunds = BookingRefund.objects.select_related("booking", "booking__user").order_by("-requested_at")
    all_reviews = Review.objects.select_related("user", "booking").order_by("-created_at")
    all_messages = ContactMessage.objects.all().order_by("-created_at")
    all_transport = TransportBooking.objects.select_related("user").all().order_by("-created_at")
    all_payments = Payment.objects.select_related("booking", "user").order_by("-created_at")
    pending_hotel_payments = bookings_qs.filter(
        payment_method="hotel",
        payment_status="pending",
    ).exclude(booking_status__in=["cancelled", "rejected"])

    food_status_choices = [
        ("Pending", "Pending"),
        ("Confirmed", "Confirmed"),
        ("Preparing", "Preparing"),
        ("Out for Delivery", "Out for Delivery"),
        ("Ready", "Ready"),
        ("Delivered", "Delivered"),
        ("Cancelled", "Cancelled"),
    ]

    context = {
        "year": year,
        "active_tab": active_tab,
        "total_bookings": bookings_qs.count(),
        "confirmed_bookings": bookings_qs.filter(booking_status="confirmed").count(),
        "checked_in_bookings": bookings_qs.filter(booking_status="checked_in").count(),
        "checked_out_bookings": bookings_qs.filter(booking_status="checked_out").count(),
        "pending_bookings": bookings_qs.filter(booking_status="pending").count(),
        "rejected_bookings": bookings_qs.filter(booking_status="rejected").count(),
        "cancelled_bookings": bookings_qs.filter(booking_status="cancelled").count(),
        "room_revenue": total_room_revenue,
        "food_revenue": total_food_revenue,
        "total_revenue": total_room_revenue + total_food_revenue,
        "food_orders": orders_qs.count(),
        "active_food_orders": orders_qs.exclude(status__in=["Delivered", "Cancelled"]).count(),
        "paid_food_orders": paid_food.count(),
        "transport_bookings": transport.count(),
        "available_rooms": all_rooms.filter(available=True).count(),
        "total_rooms": all_rooms.count(),
        "total_customers": customers.count(),
        "pending_refunds": all_refunds.filter(status="pending").count(),
        "total_refunds": all_refunds.count(),
        "total_reviews": all_reviews.count(),
        "unread_messages": all_messages.filter(is_read=False).count(),
        "recent_bookings": all_bookings[:8],
        "all_bookings": all_bookings,
        "all_rooms": all_rooms,
        "all_food_orders": list(orders_qs),
        "all_refunds": all_refunds,
        "all_reviews": all_reviews,
        "all_messages": all_messages,
        "all_transport": all_transport,
        "all_payments": all_payments,
        "pending_hotel_payments": pending_hotel_payments,
        "pending_payments_count": pending_hotel_payments.count(),
        "total_payments_count": all_payments.count(),
        "pending_transport_count": all_transport.filter(status__iexact="Pending").count(),
        "hotels": Hotel.objects.all(),
        "food_status_choices": food_status_choices,
        "customers": customers,
        "recent_notifications": recent_notifications,
        "monthly_report": monthly_report,
    }
    return render(request, "admin/reports_dashboard.html", context)


@admin_required
@require_POST
def admin_booking_action(request, booking_id):
    action = request.POST.get("action", "").strip()
    admin_note = request.POST.get("admin_note", "").strip()
    room_id = request.POST.get("room_id", "").strip()
    redirect_url = f"{reverse('admin_dashboard')}?tab=bookings#bookings-section"

    with transaction.atomic():
        booking_obj = get_object_or_404(Booking.objects.select_for_update(), id=booking_id)

        if admin_note:
            booking_obj.admin_note = admin_note

        if action == "confirm":
            if booking_obj.booking_status in ("cancelled", "rejected", "checked_out"):
                messages.error(request, f"Booking #{booking_obj.id} cannot be confirmed from status '{booking_obj.booking_status}'.")
                return redirect(redirect_url)
            booking_obj.booking_status = "confirmed"

            if room_id:
                room = get_object_or_404(Room, id=room_id)
                booking_obj.assigned_room = room
                try:
                    booking_obj.full_clean()
                except ValidationError as exc:
                    transaction.set_rollback(True)
                    messages.error(request, " ".join(exc.messages))
                    return redirect(redirect_url)
                booking_obj.save()
                notify_booking_assigned(booking_obj)
                messages.success(
                    request,
                    f"Booking #{booking_obj.id} confirmed and Room {room.room_number} assigned! Customer notified.",
                )
            else:
                booking_obj.save()
                notify_user(
                    booking_obj.user,
                    title=f"Booking #{booking_obj.id} Confirmed",
                    message=(
                        f"Your {booking_obj.room_type} booking (#{booking_obj.id}) for "
                        f"{booking_obj.check_in.strftime('%d %b %Y')} to "
                        f"{booking_obj.check_out.strftime('%d %b %Y')} has been confirmed! "
                        f"Your room number will be assigned shortly."
                    ),
                    booking=booking_obj,
                )
                messages.success(request, f"Booking #{booking_obj.id} confirmed. Now assign a room number.")

        elif action == "reject":
            if booking_obj.booking_status in ("checked_in", "checked_out"):
                messages.error(request, f"Cannot reject Booking #{booking_obj.id} after check-in.")
                return redirect(redirect_url)
            booking_obj.booking_status = "rejected"
            booking_obj.assigned_room = None
            booking_obj.save()
            note_text = f" Reason: {admin_note}" if admin_note else ""
            notify_user(
                booking_obj.user,
                title=f"Booking #{booking_obj.id} Rejected",
                message=(
                    f"We're sorry, your {booking_obj.room_type} booking (#{booking_obj.id}) for "
                    f"{booking_obj.check_in.strftime('%d %b %Y')} to "
                    f"{booking_obj.check_out.strftime('%d %b %Y')} could not be confirmed.{note_text}"
                ),
                booking=booking_obj,
            )
            messages.warning(request, f"Booking #{booking_obj.id} rejected and customer notified.")

        elif action == "assign_room":
            if booking_obj.booking_status != "confirmed":
                messages.error(
                    request,
                    f"Only confirmed bookings can be assigned a room. Confirm Booking #{booking_obj.id} first.",
                )
                return redirect(redirect_url)
            if not room_id:
                messages.error(request, "Please select an available room number.")
                return redirect(redirect_url)

            room = get_object_or_404(Room, id=room_id)
            booking_obj.assigned_room = room
            try:
                booking_obj.full_clean()
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                return redirect(redirect_url)

            booking_obj.save()
            notify_booking_assigned(booking_obj)
            messages.success(
                request,
                f"Room {room.room_number} assigned to Booking #{booking_obj.id} ({booking_obj.full_name}). Customer notified!",
            )

        elif action == "check_in":
            if not booking_obj.can_check_in:
                messages.error(request, "Booking must be confirmed with an assigned room before check-in.")
                return redirect(redirect_url)
            booking_obj.booking_status = "checked_in"
            booking_obj.checked_in_at = timezone.now()
            booking_obj.save()
            notify_user(
                booking_obj.user,
                title=f"Checked In — Room {booking_obj.assigned_room.room_number}",
                message=(
                    f"Welcome to DreamStay! You have been checked in to Room "
                    f"{booking_obj.assigned_room.room_number} ({booking_obj.room_type}) "
                    f"for Booking #{booking_obj.id}."
                ),
                booking=booking_obj,
            )
            messages.success(request, f"Booking #{booking_obj.id} marked as Checked-In.")

        elif action == "check_out":
            if booking_obj.booking_status != "checked_in":
                messages.error(request, "Only checked-in bookings can be checked out.")
                return redirect(redirect_url)
            booking_obj.booking_status = "checked_out"
            booking_obj.save()
            notify_user(
                booking_obj.user,
                title=f"Checked Out — Booking #{booking_obj.id}",
                message=(
                    f"Thank you for staying at DreamStay Hotel! Your Booking #{booking_obj.id} "
                    f"is now marked as Checked-Out. We look forward to welcoming you again."
                ),
                booking=booking_obj,
            )
            messages.success(request, f"Booking #{booking_obj.id} marked as Checked-Out.")

        else:
            messages.error(request, "Unknown booking action.")

    return redirect(redirect_url)


@admin_required
@require_POST
def admin_room_update(request):
    """Toggle room availability, update room price, or add a new room."""
    action = request.POST.get("action", "").strip()
    redirect_url = f"{reverse('admin_dashboard')}?tab=rooms#rooms-section"

    if action == "toggle":
        room_id = request.POST.get("room_id", "").strip()
        room = get_object_or_404(Room, id=room_id)
        room.available = not room.available
        room.save(update_fields=["available"])
        state = "Available" if room.available else "Unavailable"
        messages.success(request, f"Room {room.room_number} ({room.room_type}) marked as {state}.")

    elif action == "update_price":
        room_id = request.POST.get("room_id", "").strip()
        room = get_object_or_404(Room, id=room_id)
        try:
            price = Decimal(request.POST.get("price", "").strip())
            if price <= 0:
                raise ValueError("Price must be positive")
        except Exception:
            messages.error(request, "Please enter a valid positive room price.")
            return redirect(redirect_url)
        room.price = price
        room.save(update_fields=["price"])
        messages.success(request, f"Room {room.room_number} price updated to ₹{price:.2f}/night.")

    elif action == "add_room":
        room_number = request.POST.get("room_number", "").strip()
        room_type = request.POST.get("room_type", "").strip()
        price_text = request.POST.get("price", "").strip()
        hotel_id = request.POST.get("hotel_id", "").strip()
        if not room_number or not room_type or not price_text:
            messages.error(request, "Room number, room type, and price are required.")
            return redirect(redirect_url)
        if Room.objects.filter(room_number__iexact=room_number).exists():
            messages.error(request, f"Room number {room_number} already exists.")
            return redirect(redirect_url)
        try:
            price = Decimal(price_text)
            if price <= 0:
                raise ValueError("Invalid price")
        except Exception:
            messages.error(request, "Please enter a valid positive room price.")
            return redirect(redirect_url)
        hotel = Hotel.objects.filter(id=hotel_id).first() if hotel_id else Hotel.objects.first()
        if not hotel:
            hotel = Hotel.objects.create(
                name="DreamStay Hotel",
                location="Bangalore, India",
                description="Luxury Hotel & Resort",
            )
        Room.objects.create(
            hotel=hotel,
            room_number=room_number,
            room_type=room_type,
            price=price,
            available=True,
        )
        messages.success(request, f"Room {room_number} ({room_type}) added at ₹{price:.2f}/night.")
    else:
        messages.error(request, "Unknown room action.")

    return redirect(redirect_url)


@admin_required
@require_POST
def admin_refund_action(request, refund_id):
    """Approve/process or reject a customer cancellation refund request."""
    refund = get_object_or_404(BookingRefund.objects.select_related("booking", "booking__user"), id=refund_id)
    action = request.POST.get("action", "").strip()
    tx_ref = request.POST.get("transaction_reference", "").strip()
    rejection_reason = request.POST.get("rejection_reason", "").strip()
    redirect_url = f"{reverse('admin_dashboard')}?tab=refunds#refunds-section"

    if action == "process":
        if not tx_ref:
            tx_ref = f"DS-REF-{timezone.now().strftime('%Y%m%d')}-{refund.id:03d}"
        refund.status = "processed"
        refund.transaction_reference = tx_ref
        refund.rejection_reason = ""
        refund.processed_at = timezone.now()
        refund.save()
        if refund.booking.user:
            notify_user(
                refund.booking.user,
                title=f"Refund Processed — Booking #{refund.booking_id}",
                message=(
                    f"Your refund of ₹{refund.amount:.2f} for Booking #{refund.booking_id} "
                    f"has been processed. Reference: {tx_ref}."
                ),
                booking=refund.booking,
            )
        messages.success(request, f"Refund for Booking #{refund.booking_id} marked as Processed (Ref: {tx_ref}).")

    elif action == "reject":
        refund.status = "rejected"
        refund.rejection_reason = rejection_reason or "Does not meet cancellation refund criteria."
        refund.processed_at = timezone.now()
        refund.save()
        if refund.booking.user:
            notify_user(
                refund.booking.user,
                title=f"Refund Rejected — Booking #{refund.booking_id}",
                message=(
                    f"Your refund request for Booking #{refund.booking_id} was rejected. "
                    f"Reason: {refund.rejection_reason}"
                ),
                booking=refund.booking,
            )
        messages.warning(request, f"Refund for Booking #{refund.booking_id} rejected.")
    else:
        messages.error(request, "Unknown refund action.")

    return redirect(redirect_url)


@admin_required
@require_POST
def admin_review_delete(request, review_id):
    """Remove a customer review from admin dashboard."""
    review = get_object_or_404(Review, id=review_id)
    review.delete()
    messages.success(request, f"Review #{review_id} removed.")
    return redirect(f"{reverse('admin_dashboard')}?tab=reviews#reviews-section")


@admin_required
@require_POST
def admin_message_action(request, message_id):
    """Mark contact message read/unread or delete it."""
    msg = get_object_or_404(ContactMessage, id=message_id)
    action = request.POST.get("action", "").strip()
    if action == "mark_read":
        msg.is_read = True
        msg.save(update_fields=["is_read"])
        messages.success(request, f"Message from {msg.name} marked as read.")
    elif action == "mark_unread":
        msg.is_read = False
        msg.save(update_fields=["is_read"])
        messages.info(request, f"Message from {msg.name} marked as unread.")
    elif action == "delete":
        msg.delete()
        messages.success(request, "Contact message deleted.")
    return redirect(f"{reverse('admin_dashboard')}?tab=messages#messages-section")


@admin_required
@require_POST
def admin_transport_update(request, transport_id):
    """Update status of a transport booking and notify customer."""
    tb = get_object_or_404(TransportBooking.objects.select_related("user"), id=transport_id)
    new_status = request.POST.get("status", "").strip()
    admin_note = request.POST.get("admin_note", "").strip()
    valid_statuses = ("Pending", "Confirmed", "Rejected", "Completed", "Cancelled")
    if new_status in valid_statuses:
        tb.status = new_status
        if admin_note:
            tb.admin_note = admin_note
        tb.save(update_fields=["status", "admin_note"])
        if tb.user:
            note_part = f" Note: {admin_note}" if admin_note else ""
            notify_user(
                tb.user,
                title=f"Transport Booking #{tb.id}: {new_status}",
                message=(
                    f"Your {tb.service_type} ({tb.vehicle}) from {tb.pickup_location} to {tb.drop_location} "
                    f"on {tb.travel_date.strftime('%d %b %Y')} is now '{new_status}'.{note_part}"
                ),
            )
        messages.success(request, f"Transport booking #{tb.id} updated to {new_status}.")
    else:
        messages.error(request, "Invalid transport status.")
    return redirect(f"{reverse('admin_dashboard')}?tab=transport#transport-section")


@admin_required
@require_POST
def admin_mark_payment_paid(request, booking_id):
    """Mark a Pay at Hotel / pending booking payment as Paid once received at reception."""
    with transaction.atomic():
        booking_obj = get_object_or_404(
            Booking.objects.select_for_update().select_related("user"),
            id=booking_id,
        )
        if booking_obj.payment_status == "paid":
            messages.info(request, f"Booking #{booking_obj.id} is already marked as Paid.")
            return redirect(f"{reverse('admin_dashboard')}?tab=payments#payments-section")

        booking_obj.payment_status = "paid"
        booking_obj.save(update_fields=["payment_status"])

        latest_payment = booking_obj.payments.order_by("-created_at").first()
        if latest_payment and latest_payment.status == "pending":
            latest_payment.status = "paid"
            latest_payment.reference_note = "Payment received and verified by hotel admin at reception."
            latest_payment.save(update_fields=["status", "reference_note", "updated_at"])
        else:
            tx_id = f"DS-HOTEL-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
            Payment.objects.create(
                booking=booking_obj,
                user=booking_obj.user,
                payment_method=booking_obj.payment_method or "hotel",
                amount=booking_obj.total_amount,
                status="paid",
                is_demo=True,
                transaction_id=tx_id,
                reference_note="Payment collected and marked paid by hotel admin.",
            )

        if booking_obj.user:
            notify_user(
                booking_obj.user,
                title=f"Payment Received — Booking #{booking_obj.id}",
                message=(
                    f"Thank you! Your payment of ₹{booking_obj.total_amount:.2f} for Booking #{booking_obj.id} "
                    f"({booking_obj.room_type}) has been received and marked as Paid."
                ),
                booking=booking_obj,
            )

    messages.success(request, f"Booking #{booking_obj.id} payment marked as Paid.")
    return redirect(f"{reverse('admin_dashboard')}?tab=payments#payments-section")


# =====================================================
# DREAMSTAY AI ASSISTANT
# =====================================================

def _build_hotel_context_text():
    """Read only public room and menu info from the live database."""
    room_lines = []
    food_lines = []
    try:
        seen_types = {}
        for room in Room.objects.all().order_by("price", "room_number"):
            key = room.room_type.strip().lower()
            entry = seen_types.setdefault(
                key,
                {"name": room.room_type, "price": room.price, "total": 0, "avail": 0},
            )
            entry["total"] += 1
            if room.available:
                entry["avail"] += 1
        for entry in seen_types.values():
            room_lines.append(
                f"• {entry['name']}: ₹{entry['price']:.0f}/night "
                f"({entry['avail']} of {entry['total']} currently marked available)"
            )
        for food in FoodItem.objects.filter(available=True).select_related("category")[:30]:
            food_lines.append(f"• {food.name} ({food.category.name}): ₹{food.price:.0f}")
    except Exception:
        pass
    return room_lines, food_lines


def _faq_fallback_reply(question_text, room_lines=None, food_lines=None):
    """Accurate, live-DB-backed built-in hotel FAQ assistant (no external API required)."""
    q = (question_text or "").lower().strip()
    if room_lines is None or food_lines is None:
        room_lines, food_lines = _build_hotel_context_text()

    if any(k in q for k in ("password", "cvv", "otp", "card number", "pin", "secret")):
        return (
            "For your security, please never share passwords, card numbers, CVV, OTPs, "
            "or other sensitive details in chat. All payments and logins should be done "
            "directly on DreamStay's secure pages."
        )

    if any(k in q for k in ("cancel", "refund", "money back")):
        return (
            "To cancel a booking and check your refund:\n"
            "1. Log in using Customer Login and go to My Bookings.\n"
            "2. Click 'Cancel Booking' on any Pending or Confirmed booking.\n"
            "3. Confirm cancellation on the cancellation page.\n"
            "• Paid bookings automatically create a refund request that our admin reviews. "
            "You can track live updates via 'Track Refund' in My Bookings.\n"
            "• Unpaid (Pay at Hotel) bookings are cancelled with no refund due.\n"
            "Note: Checked-in, checked-out, or rejected bookings cannot be self-cancelled. "
            "For help, call +91 98765 43210 or email dreamstay@gmail.com."
        )

    if any(k in q for k in ("airport", "van", "cab", "taxi", "pickup", "drop", "transport", "travel", "shuttle")):
        return (
            "Yes! Travel with DreamStay offers complete transportation services:\n"
            "• Airport Pickup & Airport Drop\n"
            "• Hotel Pickup & Hotel Drop\n"
            "• Van Service & Transportation Booking\n"
            "• Vehicles: Sedan (up to 4), SUV (up to 6), and Van (up to 15 passengers)\n\n"
            "Visit Services → Airport & Van Booking (or /airport-van-booking/) to book a ride. "
            "Logged-in customers can track their transportation booking status right inside My Dashboard!"
        )

    if any(k in q for k in ("pay", "payment", "upi", "card", "cash", "pay at hotel")):
        return (
            "DreamStay supports exactly three convenient payment options (DEMO mode):\n"
            "1. UPI — Simple simulated demo UPI payment.\n"
            "2. Card Payment — Simple simulated demo card payment (no real card details collected).\n"
            "3. Pay at Hotel — Saves your booking as 'Pending / Pay at Hotel' until payment is received at reception.\n\n"
            "Note: This is a college demo project — no real payment gateway is connected and no real money is charged."
        )

    if any(k in q for k in ("book a room", "how to book", "booking steps", "reserve", "make a booking", "reservation")):
        return (
            "Here's how to book a room at DreamStay Hotel:\n"
            "1. Register or log in using Customer Login.\n"
            "2. Open the Rooms page (or search dates on the Home page).\n"
            "3. Click 'Check Availability' on your preferred room and pick check-in/check-out dates and guests.\n"
            "4. Fill in your guest details including your location/city and click 'Continue to Payment'.\n"
            "5. Choose UPI, Card (Demo), or Pay at Hotel.\n"
            "6. Your booking starts as Pending until our admin confirms it and assigns a room number. "
            "Then you'll see full booking details, assigned room number, and a 'Go to Dashboard' button!"
        )

    if any(k in q for k in ("status", "my booking", "assigned room", "room number", "confirm", "dashboard")):
        return (
            "To check your booking status, assigned room number, and full history:\n"
            "1. Log in with Customer Login.\n"
            "2. Open 'My Dashboard' or 'My Bookings' from the left menu.\n"
            "3. Click 'View Details' on any booking to see its complete details, assigned room number, "
            "payment status, check-in/check-out dates, and the 'Go to Dashboard' button.\n"
            "4. Your dashboard also shows your profile, booking counts, food orders, airport van bookings, "
            "and full service history!\n"
            "For privacy, I cannot access personal booking records directly in chat."
        )

    if any(k in q for k in ("food", "order", "restaurant", "menu", "eat", "dining", "meal", "breakfast", "dinner", "lunch")):
        menu_preview = "\n".join(food_lines[:10]) if food_lines else "Visit the Restaurant page to view all available dishes."
        more_note = f"\n...plus {len(food_lines) - 10} more items on the Restaurant page!" if len(food_lines) > 10 else ""
        return (
            "How to order food to your room:\n"
            "1. You need a Confirmed or Checked-In booking with an assigned room number.\n"
            "2. Go to the Restaurant page, add dishes to your cart, and click Checkout.\n"
            "3. Your assigned room number is automatically linked — choose UPI, Card, or Pay at Hotel.\n"
            "4. Track live preparation & delivery status (Pending → Confirmed → Preparing → Out for Delivery → Delivered) "
            "under My Orders → View Details.\n\n"
            f"Popular dishes currently available:\n{menu_preview}{more_note}"
        )

    if any(k in q for k in ("check-in", "check in", "check-out", "check out", "timing", "time", "early", "late")):
        return (
            "DreamStay Check-in & Check-out details:\n"
            "• Standard Check-in Time: From 2:00 PM\n"
            "• Standard Check-out Time: Until 12:00 PM\n"
            "• Online Check-in Process: Once our admin confirms your booking and assigns a room number, "
            "a 'Check In →' button appears in My Bookings so you can complete check-in right away.\n"
            "• After check-in, you can order food directly to your room and our admin handles check-out when you leave."
        )

    if any(k in q for k in ("facilit", "pool", "spa", "gym", "wifi", "wi-fi", "parking", "amenit")):
        return (
            "DreamStay Hotel & Resort offers premium facilities including:\n"
            "• Swimming Pool & Wellness Spa\n"
            "• Fitness Centre\n"
            "• High-Speed Free Wi-Fi\n"
            "• In-House Restaurant & Room Service\n"
            "• Free Parking & Valet Service\n"
            "• Airport Pickup, Drop & Van Service\n"
            "• 24/7 Guest Assistance"
        )

    if any(k in q for k in ("review", "rating", "feedback", "bangalore", "bengaluru", "guide", "gallery")):
        return (
            "Explore more on DreamStay:\n"
            "• Reviews: Read guest reviews or submit your own rating on the Reviews page.\n"
            "• Gallery: View photos of our rooms, lobby, pool, and dining on the Gallery page.\n"
            "• Bengaluru Guide: Discover top attractions near DreamStay via 'Explore Bengaluru' on the Home page."
        )

    if any(k in q for k in ("room", "price", "tariff", "rate", "suite", "deluxe", "executive", "twin", "standard", "family", "premium", "available")):
        if room_lines:
            rooms_text = "\n".join(room_lines)
        else:
            rooms_text = "• Deluxe Room, Executive Room, Suite Room, Twin Room (visit the Rooms page for current prices)."
        return (
            "Here are the room types currently listed at DreamStay Hotel:\n"
            f"{rooms_text}\n\n"
            "Note: A room marked available means it is active in our inventory. "
            "For exact availability on your travel dates, please use 'Check Availability' on the Rooms page "
            "or the date search on the Home page."
        )

    if any(k in q for k in ("contact", "phone", "call", "email", "address", "location", "where", "reach", "support")):
        return (
            "You can reach DreamStay Hotel anytime:\n"
            "• Phone: +91 98765 43210\n"
            "• Email: dreamstay@gmail.com\n"
            "• Location: Bangalore, India\n"
            "• Online Form: Visit the Contact page to send a message directly to our admin team."
        )

    if any(k in q for k in ("login", "admin", "register", "account", "sign in", "sign up")):
        return (
            "DreamStay provides separate role-based accounts:\n"
            "• New guests can click 'Register' to create a unique personal customer account.\n"
            "• Existing customers log in via Customer Login and are redirected to their personal Customer Dashboard.\n"
            "• Administrators log in via Admin Login and are redirected to the separate Admin Dashboard.\n"
            "Your bookings and history remain safely saved across logouts and logins."
        )

    if any(k in q for k in ("hi", "hello", "hey", "good morning", "good afternoon", "good evening", "help")):
        return (
            "Hello! Welcome to DreamStay Hotel & Resort 😊 I can help you with:\n"
            "• How to book a room & available room types/prices\n"
            "• Check-in & check-out timings and process\n"
            "• Booking status, assigned room number & dashboard\n"
            "• Demo payment options (UPI, Card, Pay at Hotel)\n"
            "• Cancellation & refund tracking\n"
            "• Ordering food & live restaurant menu\n"
            "• Airport pickup/drop & van transportation\n"
            "• Hotel facilities & contact details\n\n"
            "What would you like to know?"
        )

    if any(k in q for k in ("thank", "thanks", "bye", "great", "awesome")):
        return (
            "You're very welcome! Thank you for choosing DreamStay Hotel & Resort. "
            "Feel free to ask anytime if you need help with your stay!"
        )

    return (
        "I'm here to help with DreamStay Hotel questions! Here are quick topics I can answer:\n"
        "• How to book a room\n"
        "• Available room types and prices\n"
        "• Payment options (UPI, Card, Pay at Hotel)\n"
        "• How to check booking status & assigned room\n"
        "• How to cancel a booking & track refunds\n"
        "• How to order food & restaurant menu\n"
        "• Airport pickup, drop & van booking\n"
        "• Check-in and check-out details\n"
        "• How to contact the hotel (+91 98765 43210 | dreamstay@gmail.com)\n\n"
        "Try asking one of those questions or tap a suggestion below!"
    )


def _call_openai_if_configured(instructions, clean_messages):
    """Optionally call OpenAI Chat Completions API if OPENAI_API_KEY env var is set."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": instructions}, *clean_messages],
        "temperature": 0.4,
        "max_tokens": 350,
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    if choices and isinstance(choices[0], dict):
        return (choices[0].get("message", {}).get("content") or "").strip() or None
    return None


def _call_ollama_if_running(instructions, clean_messages):
    """Optionally call a local Ollama server if OLLAMA_ENABLED=1 or reachable locally."""
    if os.environ.get("OLLAMA_ENABLED", "0").strip().lower() not in ("1", "true", "yes"):
        return None
    base_url = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip().rstrip("/")
    model = os.environ.get("OLLAMA_MODEL", "gemma3:1b").strip() or "gemma3:1b"
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": instructions}, *clean_messages],
        "stream": False,
        "options": {"temperature": 0.35, "num_predict": 350, "num_ctx": 4096},
    }
    req = urllib.request.Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (data.get("message", {}).get("content") or "").strip() or None


@require_POST
def ai_assistant_chat(request):
    """Answer DreamStay AI Assistant questions using OpenAI (if env configured), Ollama (if enabled), or built-in FAQ fallback."""
    logger = logging.getLogger(__name__)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
        return JsonResponse({"reply": "Please send your question again."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"reply": "Please send your question again."}, status=400)

    raw_messages = payload.get("messages", [])
    if not isinstance(raw_messages, list) or not raw_messages:
        return JsonResponse({"reply": "Please type your question to get started."}, status=400)

    clean_messages = []
    for item in raw_messages[-10:]:
        if not isinstance(item, dict) or item.get("role") not in ("user", "assistant"):
            continue
        text = item.get("content", "")
        if isinstance(text, str) and text.strip():
            clean_messages.append({"role": item["role"], "content": text.strip()[:1200]})

    if not clean_messages or clean_messages[-1]["role"] != "user":
        return JsonResponse({"reply": "Please enter your question."}, status=400)

    last_question = clean_messages[-1]["content"]
    room_lines, food_lines = _build_hotel_context_text()
    hotel_context = "\n".join([
        "DreamStay Hotel & Resort, Bangalore, India.",
        "Contact: +91 98765 43210 | dreamstay@gmail.com.",
        "Check-in: From 2:00 PM | Check-out: Until 12:00 PM.",
        "Rooms:",
        "\n".join(room_lines) if room_lines else "Deluxe, Executive, Suite, and Twin rooms.",
        "Restaurant Menu:",
        "\n".join(food_lines) if food_lines else "See Restaurant page.",
    ])
    instructions = (
        "You are the friendly AI concierge for DreamStay Hotel & Resort. "
        "Answer clearly, politely, and concisely using only the hotel facts below. "
        "Never ask for passwords, card numbers, CVV, or OTPs. "
        "For personal booking/refund records, direct guests to My Bookings. "
        "For date-specific room availability, direct guests to the Rooms page availability checker.\n\n"
        + hotel_context
    )

    reply = None
    source = "faq"

    try:
        reply = _call_openai_if_configured(instructions, clean_messages)
        if reply:
            source = "openai"
    except Exception:
        logger.warning("OpenAI call failed; falling back.")

    if not reply:
        try:
            reply = _call_ollama_if_running(instructions, clean_messages)
            if reply:
                source = "ollama"
        except Exception:
            logger.warning("Ollama call failed; falling back to built-in FAQ assistant.")

    if not reply:
        reply = _faq_fallback_reply(last_question, room_lines, food_lines)
        source = "faq"

    return JsonResponse({"reply": reply, "source": source})


@admin_required
@require_POST
def admin_food_order_update(request, order_id):
    order = get_object_or_404(FoodOrder.objects.select_related("user", "booking"), id=order_id)
    new_status = request.POST.get("status", "").strip()
    new_payment_status = request.POST.get("payment_status", "").strip()
    valid_statuses = {choice[0] for choice in FoodOrder.STATUS_CHOICES}
    redirect_url = f"{reverse('admin_dashboard')}?tab=food#food-section"

    changed_status = False
    if new_status and new_status in valid_statuses and new_status != order.status:
        order.status = new_status
        changed_status = True

    if new_payment_status in ("Pending", "Paid"):
        order.payment_status = new_payment_status

    order.save()

    if changed_status:
        notify_user(
            order.user,
            title=f"Food Order #{order.id}: {order.status}",
            message=(
                f"Your food order #{order.id} for Room {order.room_number or 'N/A'} "
                f"is now '{order.status}'. {food_status_description(order.status)}"
            ),
            booking=order.booking,
            food_order=order,
        )

    messages.success(
        request,
        f"Food Order #{order.id} (Room {order.room_number or 'N/A'}) updated to {order.status}.",
    )
    return redirect(redirect_url)
