import uuid
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class BaseModel(models.Model):
    """
    Abstract base model providing UUID primary key and timestamp tracking.
    All application entities can inherit from this.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ['-created_at']


class VehicleType(models.TextChoices):
    # Must match mobile/src/lib/vehicles.ts. Prices live in FareRule (editable in /admin).
    BIKE = 'bike', 'GoBike'
    CAR4 = 'car4', 'GoCar 4 Seats'
    CAR7 = 'car7', 'GoCar 7 Seats'


class DriverProfile(BaseModel):
    """
    Model for managing driver details.
    """
    STATUS_CHOICES = [
        ('OFFLINE', 'Offline'),
        ('ONLINE', 'Online'),
        ('BUSY', 'Busy'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='driver_profile')
    phone = models.CharField(max_length=12, unique=True, help_text="Phone number (+84...)")
    full_name = models.CharField(max_length=150, default='')
    license_number = models.CharField(
        max_length=50, unique=True, null=True, blank=True, default=None, help_text="Driving license number"
    )
    vehicle_plate = models.CharField(
        max_length=20, blank=True, default='', help_text="Vehicle license plate"
    )
    vehicle_type = models.CharField(
        max_length=10, choices=VehicleType.choices, default=VehicleType.BIKE, db_index=True
    )
    vehicle_name = models.CharField(max_length=100, blank=True, default='', help_text="e.g. Honda Vision · Red")
    is_approved = models.BooleanField(default=False, help_text="Admin approval status")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='OFFLINE', db_index=True)
    current_latitude = models.FloatField(null=True, blank=True, help_text="Current GPS latitude")
    current_longitude = models.FloatField(null=True, blank=True, help_text="Current GPS longitude")
    current_heading = models.FloatField(null=True, blank=True, help_text="Heading in degrees (0 = North)")
    location_updated_at = models.DateTimeField(null=True, blank=True)
    rating = models.FloatField(default=5.0)

    class Meta:
        verbose_name = "Driver Profile"
        verbose_name_plural = "Driver Profiles"

    def __str__(self):
        return f"{self.full_name or self.user.username} - {self.status}"


class FareRule(BaseModel):
    """
    Price list for one vehicle type, editable in /admin without a deploy.

    fare = base_fare (covers the first base_km) + per_km * (km - base_km), at least
    minimum_fare, rounded to 1.000đ. The platform keeps commission_percent of the
    fare; the rest is the driver's earning. See core/pricing.py.
    """
    vehicle_type = models.CharField(max_length=10, choices=VehicleType.choices, unique=True)
    display_name = models.CharField(max_length=50)
    seats = models.PositiveSmallIntegerField(default=1)
    base_fare = models.PositiveIntegerField(help_text="VND, covers the first base_km")
    base_km = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('2'))
    per_km = models.PositiveIntegerField(help_text="VND per km after base_km")
    minimum_fare = models.PositiveIntegerField(default=0, help_text="VND")
    commission_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('20'),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Platform fee taken from the fare (%)",
    )
    is_active = models.BooleanField(default=True, help_text="Inactive types can't be booked")

    class Meta:
        ordering = ['base_fare']

    def __str__(self):
        return f"{self.display_name} ({self.vehicle_type})"


class Route(BaseModel):
    """
    A road route between two points, fetched from Geoapify and cached.

    Endpoints are rounded (see core/routing.py) so the same trip reuses one row
    instead of calling the API again. `geometry` is a GeoJSON LineString with
    [lng, lat] coordinates, ready to draw with MapLibre.
    """
    PROVIDER_CHOICES = [
        ('geoapify', 'Geoapify'),
        ('straight_line', 'Straight-line estimate'),
    ]

    mode = models.CharField(max_length=20, help_text="Geoapify mode: motorcycle / drive")
    from_lat = models.FloatField()
    from_lng = models.FloatField()
    to_lat = models.FloatField()
    to_lng = models.FloatField()
    distance_m = models.PositiveIntegerField()
    duration_s = models.PositiveIntegerField()
    geometry = models.JSONField(help_text="GeoJSON LineString, coordinates [lng, lat]")
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default='geoapify')

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['mode', 'from_lat', 'from_lng', 'to_lat', 'to_lng'], name='unique_route_endpoints'
            ),
        ]

    def __str__(self):
        return f"{self.mode} {self.distance_m}m ({self.provider})"


class Ride(BaseModel):
    """
    Model for managing ride bookings.
    """
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('ACCEPTED', 'Accepted'),
        ('ARRIVED', 'Arrived'),
        ('IN_PROGRESS', 'In Progress'),
        ('COMPLETED', 'Completed'),
        ('CANCELLED', 'Cancelled'),
    ]
    ACTIVE_STATUSES = ('PENDING', 'ACCEPTED', 'ARRIVED', 'IN_PROGRESS')
    CANCELLED_BY_CHOICES = [('customer', 'Customer'), ('driver', 'Driver'), ('system', 'System')]

    customer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='customer_rides')
    driver = models.ForeignKey(DriverProfile, on_delete=models.SET_NULL, null=True, blank=True, related_name='driver_rides')
    vehicle_type = models.CharField(max_length=10, choices=VehicleType.choices, default=VehicleType.BIKE)

    pickup_address = models.CharField(max_length=255, help_text="Pickup address")
    pickup_lat = models.FloatField()
    pickup_lng = models.FloatField()
    dropoff_address = models.CharField(max_length=255, help_text="Dropoff address")
    dropoff_lat = models.FloatField()
    dropoff_lng = models.FloatField()

    # Pickup -> dropoff route (what the customer pays for)
    route = models.ForeignKey(Route, on_delete=models.SET_NULL, null=True, blank=True, related_name='rides')
    # Driver position at accept time -> pickup
    approach_route = models.ForeignKey(
        Route, on_delete=models.SET_NULL, null=True, blank=True, related_name='approach_rides'
    )
    distance_m = models.PositiveIntegerField(default=0)
    duration_s = models.PositiveIntegerField(default=0)
    PAYMENT_METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('wallet', 'Wallet'),
        ('card', 'Credit/Debit Card'),
    ]

    fare = models.PositiveIntegerField(help_text="Ride fare (VND), locked at booking")
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0'))
    commission = models.PositiveIntegerField(default=0, help_text="Platform fee taken from driver (VND)")
    driver_earning = models.PositiveIntegerField(default=0, help_text="Driver receives = fare - commission (VND)")
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_METHOD_CHOICES, default='cash'
    )
    # When the current search for a driver started (reset when a driver cancels).
    dispatched_at = models.DateTimeField(null=True, blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING', db_index=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    arrived_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.CharField(max_length=10, choices=CANCELLED_BY_CHOICES, blank=True, default='')
    cancel_reason = models.CharField(max_length=255, blank=True, default='')

    rating = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Rating 1-5")
    rating_comment = models.CharField(max_length=500, blank=True, default='')

    class Meta:
        verbose_name = "Ride"
        verbose_name_plural = "Rides"
        ordering = ['-created_at']
        constraints = [
            # Enforced by the DB so two concurrent requests can't both succeed.
            models.UniqueConstraint(
                fields=['customer'], condition=Q(status__in=('PENDING', 'ACCEPTED', 'ARRIVED', 'IN_PROGRESS')),
                name='one_active_ride_per_customer',
            ),
            models.UniqueConstraint(
                fields=['driver'], condition=Q(status__in=('ACCEPTED', 'ARRIVED', 'IN_PROGRESS')),
                name='one_active_ride_per_driver',
            ),
        ]
        indexes = [models.Index(fields=['status', 'vehicle_type'])]

    def __str__(self):
        return f"Ride #{self.id} - {self.status}"


class RideOffer(BaseModel):
    """
    A ride offered to one driver, who has a few seconds to accept or decline.

    The dispatcher (core/dispatch.py) offers a PENDING ride to the nearest free
    drivers in small batches. A driver gets at most one open offer at a time and
    is never offered the same ride twice.
    """
    STATUS_CHOICES = [
        ('PENDING', 'Đang chờ'),
        ('ACCEPTED', 'Đã nhận'),
        ('DECLINED', 'Từ chối'),
        ('EXPIRED', 'Hết hạn'),
        ('WITHDRAWN', 'Đã rút'),  # ride taken by someone else or cancelled
    ]

    ride = models.ForeignKey(Ride, on_delete=models.CASCADE, related_name='offers')
    driver = models.ForeignKey(DriverProfile, on_delete=models.CASCADE, related_name='offers')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING', db_index=True)
    distance_m = models.PositiveIntegerField(default=0, help_text="Driver -> pickup at offer time")
    expires_at = models.DateTimeField(db_index=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['ride', 'driver'], name='one_offer_per_ride_driver'),
        ]

    def __str__(self):
        return f"Offer {self.ride_id} -> {self.driver_id} ({self.status})"


class RideSummary(Ride):
    """
    Proxy model for the operations dashboard and analytics reporting.
    Does not create a separate database table.
    """
    class Meta:
        proxy = True
        verbose_name = "Ride Summary & Analytics"
        verbose_name_plural = "Rides Summary & Analytics"
