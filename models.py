from django.core.exceptions import ValidationError
from django.db import models
from django.contrib.auth.models import User


# =====================================================
# CUSTOMER PROFILE MODEL
# =====================================================

class CustomerProfile(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='profile'
    )
    phone = models.CharField(max_length=20, blank=True, default='')
    address = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Profile: {self.user.username}"


# =====================================================
# HOTEL MODEL
# =====================================================

class Hotel(models.Model):
    name = models.CharField(max_length=100)
    location = models.CharField(max_length=200)
    description = models.TextField()

    def __str__(self):
        return self.name


# =====================================================
# ROOM MODEL
# =====================================================

class Room(models.Model):
    hotel = models.ForeignKey(
        Hotel,
        on_delete=models.CASCADE
    )
    room_number = models.CharField(max_length=20)
    room_type = models.CharField(max_length=50)
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )
    available = models.BooleanField(default=True)

    def __str__(self):
        return f"Room {self.room_number} ({self.room_type})"


# =====================================================
# BOOKING MODEL
# =====================================================

class Booking(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True
    )

    # -------------------------
    # Guest Information
    # -------------------------

    first_name = models.CharField(
        max_length=100
    )

    last_name = models.CharField(
        max_length=100,
        blank=True
    )

    email = models.EmailField()

    phone = models.CharField(
        max_length=20
    )

    location = models.CharField(
        max_length=200,
        blank=True,
        default=''
    )

    # -------------------------
    # Stay Details
    # -------------------------

    room_type = models.CharField(
        max_length=100
    )

    check_in = models.DateField()

    check_out = models.DateField()

    guests = models.PositiveIntegerField(
        default=1
    )

    rooms = models.PositiveIntegerField(
        default=1
    )

    # -------------------------
    # Assigned Room
    # -------------------------

    assigned_room = models.ForeignKey(
        Room,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_bookings'
    )

    checked_in_at = models.DateTimeField(
        null=True,
        blank=True
    )

    admin_note = models.TextField(
        blank=True,
        default=''
    )

    # -------------------------
    # Special Requests
    # -------------------------

    special_requests = models.TextField(
        blank=True
    )

    # -------------------------
    # Payment Information
    # -------------------------

    PAYMENT_METHODS = [
        ('upi', 'UPI'),
        ('card', 'Card'),
        ('hotel', 'Pay at Hotel'),
    ]

    PAYMENT_STATUS = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('failed', 'Failed'),
    ]

    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_METHODS,
        default='card'
    )

    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS,
        default='pending'
    )

    # -------------------------
    # Booking Status
    # -------------------------

    BOOKING_STATUS = [
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('rejected', 'Rejected'),
        ('checked_in', 'Checked-In'),
        ('checked_out', 'Checked-Out'),
        ('cancelled', 'Cancelled'),
    ]

    booking_status = models.CharField(
        max_length=20,
        choices=BOOKING_STATUS,
        default='pending'
    )

    # -------------------------
    # Total Amount
    # -------------------------

    total_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    # -------------------------
    # Booking Created Date
    # -------------------------

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def can_check_in(self):
        return self.booking_status == 'confirmed' and self.assigned_room_id is not None

    @property
    def payment_status_label(self):
        if self.payment_method == 'hotel' and self.payment_status == 'pending':
            return 'Pending / Pay at Hotel'
        if self.payment_status == 'failed':
            return 'Payment Failed (Demo)'
        if self.payment_status == 'paid':
            return 'Paid (Demo)'
        return self.get_payment_status_display()

    @property
    def latest_payment(self):
        return self.payments.order_by('-created_at').first()

    def clean(self):
        super().clean()
        if self.check_in and self.check_out and self.check_out <= self.check_in:
            raise ValidationError("Check-out date must be after check-in date.")

        if self.assigned_room:
            if self.booking_status not in ('confirmed', 'checked_in', 'checked_out'):
                raise ValidationError(
                    "Only confirmed bookings can have an assigned room number."
                )
            if self.assigned_room.room_type.strip().lower() != (self.room_type or '').strip().lower():
                raise ValidationError(
                    f"Room {self.assigned_room.room_number} is a {self.assigned_room.room_type}, "
                    f"not a {self.room_type}."
                )
            if not self.assigned_room.available:
                previous = Booking.objects.filter(pk=self.pk).first() if self.pk else None
                if not previous or previous.assigned_room_id != self.assigned_room_id:
                    raise ValidationError(
                        f"Room {self.assigned_room.room_number} is currently marked unavailable."
                    )
            if self.booking_status in ('confirmed', 'checked_in') and self.check_in and self.check_out:
                conflict = Booking.objects.filter(
                    assigned_room=self.assigned_room,
                    booking_status__in=['confirmed', 'checked_in'],
                    check_in__lt=self.check_out,
                    check_out__gt=self.check_in,
                ).exclude(pk=self.pk).first()
                if conflict:
                    raise ValidationError(
                        f"Room {self.assigned_room.room_number} is already assigned to "
                        f"Booking #{conflict.id} ({conflict.full_name}) for "
                        f"{conflict.check_in} to {conflict.check_out}."
                    )

    def __str__(self):
        return f"#{self.id} - {self.first_name} {self.last_name} - {self.room_type}"


# =====================================================
# RESTAURANT / FOOD MODELS
# =====================================================

class FoodCategory(models.Model):

    name = models.CharField(
        max_length=100
    )

    def __str__(self):
        return self.name


class FoodItem(models.Model):

    category = models.ForeignKey(
        FoodCategory,
        on_delete=models.CASCADE,
        related_name='foods'
    )

    name = models.CharField(
        max_length=100
    )

    description = models.TextField()

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    image = models.ImageField(
        upload_to='food/'
    )

    available = models.BooleanField(
        default=True
    )

    def __str__(self):
        return self.name


class FoodOrder(models.Model):

    STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Confirmed', 'Confirmed'),
        ('Preparing', 'Preparing'),
        ('Out for Delivery', 'Out for Delivery'),
        ('Ready', 'Ready'),
        ('Delivered', 'Delivered'),
        ('Cancelled', 'Cancelled'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE
    )

    booking = models.ForeignKey(
        Booking,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='food_orders'
    )

    order_date = models.DateTimeField(
        auto_now_add=True
    )

    status = models.CharField(
        max_length=25,
        choices=STATUS_CHOICES,
        default='Pending'
    )

    total_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    PAYMENT_METHOD_CHOICES = [
        ('UPI', 'UPI'),
        ('Card', 'Credit / Debit Card'),
        ('Cash', 'Pay at Hotel'),
    ]

    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_METHOD_CHOICES,
        default='Cash'
    )

    payment_status = models.CharField(
        max_length=20,
        choices=[
            ('Pending', 'Pending'),
            ('Paid', 'Paid'),
        ],
        default='Pending'
    )

    phone = models.CharField(
        max_length=20,
        blank=True,
        default=""
    )

    room_number = models.CharField(
        max_length=20,
        blank=True,
        default=""
    )

    instructions = models.TextField(
        blank=True,
        default=""
    )

    def __str__(self):
        return f"Order #{self.id} - {self.user.username}"


class OrderItem(models.Model):

    order = models.ForeignKey(
        FoodOrder,
        on_delete=models.CASCADE,
        related_name='items'
    )

    food = models.ForeignKey(
        FoodItem,
        on_delete=models.CASCADE
    )

    quantity = models.PositiveIntegerField(
        default=1
    )

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    @property
    def subtotal(self):
        return self.price * self.quantity

    def __str__(self):
        return f"{self.food.name} x {self.quantity}"


# =====================================================
# NOTIFICATION MODEL
# =====================================================

class Notification(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notifications'
    )
    booking = models.ForeignKey(
        Booking,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications'
    )
    food_order = models.ForeignKey(
        FoodOrder,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications'
    )
    title = models.CharField(max_length=150)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username}: {self.title}"


# =====================================================
# DEMO PAYMENT TRANSACTION MODEL
# =====================================================

class Payment(models.Model):
    METHOD_CHOICES = [
        ('upi', 'UPI'),
        ('card', 'Card'),
        ('hotel', 'Pay at Hotel'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending / Pay at Hotel'),
        ('paid', 'Paid (Demo)'),
        ('failed', 'Failed (Demo)'),
    ]

    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name='payments'
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='payments'
    )
    payment_method = models.CharField(
        max_length=20,
        choices=METHOD_CHOICES
    )
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending'
    )
    is_demo = models.BooleanField(default=True)
    transaction_id = models.CharField(
        max_length=64,
        unique=True
    )
    reference_note = models.CharField(
        max_length=255,
        blank=True,
        default=''
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.transaction_id} - Booking #{self.booking_id} ({self.get_status_display()})"


# =====================================================
# TRANSPORT BOOKING MODEL
# =====================================================

class TransportBooking(models.Model):

    SERVICE_CHOICES = [
        ('Airport Pickup', 'Airport Pickup'),
        ('Airport Drop', 'Airport Drop'),
        ('Hotel Pickup', 'Hotel Pickup'),
        ('Hotel Drop', 'Hotel Drop'),
        ('Van Service', 'Van Service'),
        ('Transportation Booking', 'Transportation Booking'),
        ('Local Travel', 'Local Travel'),
    ]

    VEHICLE_CHOICES = [
        ('Sedan', 'Sedan'),
        ('SUV', 'SUV'),
        ('Van', 'Van'),
    ]

    STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Confirmed', 'Confirmed'),
        ('Rejected', 'Rejected'),
        ('Completed', 'Completed'),
        ('Cancelled', 'Cancelled'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='transport_bookings'
    )

    name = models.CharField(
        max_length=100
    )

    email = models.EmailField()

    phone = models.CharField(
        max_length=15
    )

    service_type = models.CharField(
        max_length=30,
        choices=SERVICE_CHOICES
    )

    pickup_location = models.CharField(
        max_length=200
    )

    drop_location = models.CharField(
        max_length=200
    )

    travel_date = models.DateField()

    travel_time = models.TimeField()

    vehicle = models.CharField(
        max_length=20,
        choices=VEHICLE_CHOICES
    )

    passengers = models.PositiveIntegerField(
        default=1
    )

    notes = models.TextField(
        blank=True,
        default=''
    )

    admin_note = models.TextField(
        blank=True,
        default=''
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='Pending'
    )

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"#{self.id} {self.name} - {self.service_type} ({self.vehicle}) - {self.travel_date}"


# =====================================================
# HOTEL REVIEW / RATING MODEL
# =====================================================

class Review(models.Model):

    RATING_CHOICES = [
        (1, '1 Star'),
        (2, '2 Stars'),
        (3, '3 Stars'),
        (4, '4 Stars'),
        (5, '5 Stars'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE
    )

    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        null=True,
        blank=True
    )

    rating = models.PositiveIntegerField(
        choices=RATING_CHOICES
    )

    review = models.TextField()

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"{self.user.username} - {self.rating} Stars"


# =====================================================
# CONTACT MESSAGE MODEL
# =====================================================

class ContactMessage(models.Model):
    name = models.CharField(max_length=100)
    email = models.EmailField()
    subject = models.CharField(max_length=200, blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} - {self.subject or 'Contact message'}"


# =====================================================
# ROOM BOOKING REFUND TRACKING MODEL
# =====================================================

class BookingRefund(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processed', 'Processed'),
        ('rejected', 'Rejected'),
    ]

    booking = models.OneToOneField(
        Booking,
        on_delete=models.PROTECT,
        related_name='refund'
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending'
    )
    reason = models.CharField(max_length=255, blank=True, default='')
    rejection_reason = models.TextField(blank=True, default='')
    transaction_reference = models.CharField(max_length=100, blank=True, default='')
    requested_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-requested_at']

    def __str__(self):
        return f"Refund for Booking #{self.booking_id} ({self.get_status_display()})"
