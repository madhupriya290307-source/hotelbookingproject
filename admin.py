from django import forms
from django.contrib import admin
from .models import (
    Booking,
    BookingRefund,
    ContactMessage,
    CustomerProfile,
    FoodCategory,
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
from .views import food_status_description, get_available_rooms_for_booking, notify_booking_assigned, notify_user


# =====================================================
# CUSTOMER PROFILE
# =====================================================

@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'phone', 'created_at')
    search_fields = ('user__username', 'user__email', 'user__first_name', 'phone')


# =====================================================
# HOTEL
# =====================================================

@admin.register(Hotel)
class HotelAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'location')


# =====================================================
# ROOM
# =====================================================

@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ('id', 'room_number', 'room_type', 'price', 'available')
    list_filter = ('room_type', 'available')
    search_fields = ('room_number', 'room_type')


# =====================================================
# BOOKING
# =====================================================

class BookingAdminForm(forms.ModelForm):
    class Meta:
        model = Booking
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            available_qs = get_available_rooms_for_booking(self.instance)
            if self.instance.assigned_room_id:
                available_qs = available_qs | Room.objects.filter(pk=self.instance.assigned_room_id)
            self.fields['assigned_room'].queryset = available_qs.distinct().order_by('room_number')


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    form = BookingAdminForm

    list_display = (
        'id',
        'guest_name',
        'user',
        'room_type',
        'location',
        'assigned_room',
        'check_in',
        'check_out',
        'guests',
        'rooms',
        'total_amount',
        'payment_method',
        'payment_status',
        'booking_status',
        'created_at',
    )

    list_filter = (
        'payment_status',
        'booking_status',
        'payment_method',
        'room_type',
        'check_in',
    )

    search_fields = (
        'first_name',
        'last_name',
        'email',
        'phone',
        'room_type',
        'location',
        'user__username',
        'assigned_room__room_number',
    )

    ordering = ('-created_at',)
    list_per_page = 20

    @admin.display(description='Guest Name')
    def guest_name(self, obj):
        return f"{obj.first_name} {obj.last_name}".strip()

    def save_model(self, request, obj, form, change):
        old_room_id = None
        old_status = None
        if change and obj.pk:
            previous = Booking.objects.filter(pk=obj.pk).first()
            if previous:
                old_room_id = previous.assigned_room_id
                old_status = previous.booking_status

        super().save_model(request, obj, form, change)

        if obj.user:
            if obj.assigned_room_id and (obj.assigned_room_id != old_room_id or obj.booking_status != old_status) and obj.booking_status == 'confirmed':
                notify_booking_assigned(obj)
            elif obj.booking_status != old_status:
                if obj.booking_status == 'confirmed':
                    notify_user(
                        obj.user,
                        title=f"Booking #{obj.id} Confirmed",
                        message=(
                            f"Your {obj.room_type} booking (#{obj.id}) for "
                            f"{obj.check_in.strftime('%d %b %Y')} to {obj.check_out.strftime('%d %b %Y')} "
                            f"has been confirmed."
                        ),
                        booking=obj,
                    )
                elif obj.booking_status == 'rejected':
                    notify_user(
                        obj.user,
                        title=f"Booking #{obj.id} Rejected",
                        message=(
                            f"Your {obj.room_type} booking (#{obj.id}) could not be confirmed."
                            + (f" Reason: {obj.admin_note}" if obj.admin_note else "")
                        ),
                        booking=obj,
                    )


# =====================================================
# FOOD CATEGORY
# =====================================================

@admin.register(FoodCategory)
class FoodCategoryAdmin(admin.ModelAdmin):
    list_display = ('id', 'name')


# =====================================================
# FOOD ITEM
# =====================================================

@admin.register(FoodItem)
class FoodItemAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'category', 'price', 'available')
    list_filter = ('category', 'available')
    search_fields = ('name', 'description')


# =====================================================
# FOOD ORDER
# =====================================================

class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ('food', 'quantity', 'price')


@admin.register(FoodOrder)
class FoodOrderAdmin(admin.ModelAdmin):
    inlines = [OrderItemInline]

    list_display = (
        'id',
        'user',
        'room_number',
        'booking',
        'order_date',
        'status',
        'payment_method',
        'payment_status',
        'total_amount',
    )

    list_filter = ('status', 'payment_status', 'payment_method')
    search_fields = ('user__username', 'room_number', 'phone')

    def save_model(self, request, obj, form, change):
        old_status = None
        if change and obj.pk:
            previous = FoodOrder.objects.filter(pk=obj.pk).first()
            if previous:
                old_status = previous.status

        super().save_model(request, obj, form, change)

        if old_status and obj.status != old_status:
            notify_user(
                obj.user,
                title=f"Food Order #{obj.id}: {obj.status}",
                message=(
                    f"Your food order #{obj.id} for Room {obj.room_number or 'N/A'} "
                    f"is now '{obj.status}'. {food_status_description(obj.status)}"
                ),
                booking=obj.booking,
                food_order=obj,
            )


# =====================================================
# ORDER ITEM
# =====================================================

@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ('id', 'order', 'food', 'quantity', 'price')


# =====================================================
# NOTIFICATION
# =====================================================

@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'title', 'booking', 'food_order', 'is_read', 'created_at')
    list_filter = ('is_read', 'created_at')
    search_fields = ('user__username', 'title', 'message')
    ordering = ('-created_at',)


# =====================================================
# PAYMENTS
# =====================================================

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        'transaction_id',
        'booking',
        'user',
        'payment_method',
        'amount',
        'status',
        'is_demo',
        'created_at',
    )
    list_filter = ('payment_method', 'status', 'is_demo', 'created_at')
    search_fields = ('transaction_id', 'booking__id', 'user__username', 'reference_note')
    ordering = ('-created_at',)


# =====================================================
# TRANSPORT BOOKING
# =====================================================

@admin.register(TransportBooking)
class TransportBookingAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'name',
        'user',
        'email',
        'service_type',
        'vehicle',
        'passengers',
        'travel_date',
        'status',
    )
    list_filter = ('service_type', 'vehicle', 'status')
    search_fields = ('name', 'email', 'phone', 'pickup_location', 'drop_location')


# =====================================================
# REVIEWS
# =====================================================

@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'rating', 'review_preview', 'created_at')
    list_filter = ('rating', 'created_at')
    search_fields = ('user__username', 'user__email', 'review')
    ordering = ('-created_at',)

    @admin.display(description='Review')
    def review_preview(self, obj):
        return obj.review[:60] + ('...' if len(obj.review) > 60 else '')


# =====================================================
# CONTACT MESSAGES
# =====================================================

@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'email', 'subject', 'created_at', 'is_read')
    list_filter = ('is_read', 'created_at')
    search_fields = ('name', 'email', 'subject', 'message')
    ordering = ('-created_at',)
    list_per_page = 20

    @admin.action(description='Mark selected messages as read')
    def mark_read(self, request, queryset):
        queryset.update(is_read=True)

    actions = ('mark_read',)


# =====================================================
# BOOKING REFUNDS
# =====================================================

@admin.register(BookingRefund)
class BookingRefundAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'booking',
        'amount',
        'status',
        'transaction_reference',
        'requested_at',
        'processed_at',
    )
    list_filter = ('status', 'requested_at')
    search_fields = ('booking__id', 'booking__first_name', 'booking__last_name', 'transaction_reference')
    ordering = ('-requested_at',)
