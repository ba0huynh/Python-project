import csv
from datetime import timedelta

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group, User
from django.db.models import Count, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from rest_framework_simplejwt.token_blacklist import admin as _token_blacklist_admin  # noqa: F401
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from unfold.admin import ModelAdmin, TabularInline
from unfold.decorators import display
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm
from unfold.views import ChangeList

from accounts.models import Customer
from .models import DriverProfile, FareRule, Ride, RideOffer, RideSummary, Route, VehicleType


# ==============================================================================
# CẤU HÌNH THƯƠNG HIỆU & VIỆT HÓA NHÃN MODEL (KHÔNG TẠO MIGRATION MỚI)
# ==============================================================================
admin.site.site_header = "GoXe Admin"
admin.site.site_title = "GoXe Admin"
admin.site.index_title = "Bảng điều khiển quản trị GoXe"
admin.site.site_url = getattr(settings, "WEB_APP_URL", "https://pyweb.jobfling.com")

DriverProfile._meta.verbose_name = "Hồ sơ tài xế"
DriverProfile._meta.verbose_name_plural = "Hồ sơ tài xế"
FareRule._meta.verbose_name = "Bảng giá dịch vụ"
FareRule._meta.verbose_name_plural = "Bảng giá dịch vụ"
for _fname, _vname in (
    ('display_name', 'Tên dịch vụ'),
    ('vehicle_type', 'Loại xe'),
    ('seats', 'Số chỗ'),
    ('base_fare', 'Giá mở cửa (₫)'),
    ('base_km', 'Km mở cửa'),
    ('per_km', 'Giá mỗi km (₫)'),
    ('minimum_fare', 'Giá tối thiểu (₫)'),
    ('commission_percent', 'Chiết khấu (%)'),
    ('is_active', 'Đang bật'),
):
    FareRule._meta.get_field(_fname).verbose_name = _vname
Ride._meta.verbose_name = "Chuyến đi"
Ride._meta.verbose_name_plural = "Chuyến đi"
Route._meta.verbose_name = "Tuyến đường"
Route._meta.verbose_name_plural = "Cache tuyến đường"
RideSummary._meta.verbose_name = "Thống kê & Doanh thu"
RideSummary._meta.verbose_name_plural = "Thống kê & Doanh thu"
RideOffer._meta.verbose_name = "Lời mời nhận cuốc"
RideOffer._meta.verbose_name_plural = "Lịch sử đẩy cuốc"
OutstandingToken._meta.verbose_name = "Token đang hoạt động"
OutstandingToken._meta.verbose_name_plural = "Token đang hoạt động"
BlacklistedToken._meta.verbose_name = "Token đã thu hồi"
BlacklistedToken._meta.verbose_name_plural = "Token đã thu hồi"


VEHICLE_TYPE_LABELS = {
    VehicleType.BIKE: "GoBike",
    VehicleType.CAR4: "GoCar 4 chỗ",
    VehicleType.CAR7: "GoCar 7 chỗ",
}

RIDE_STATUS_LABELS = {
    'PENDING': 'Chờ tài xế',
    'ACCEPTED': 'Đã nhận',
    'ARRIVED': 'Đã đến điểm đón',
    'IN_PROGRESS': 'Đang di chuyển',
    'COMPLETED': 'Hoàn thành',
    'CANCELLED': 'Đã hủy',
}

RIDE_STATUS_BADGE_VARIANTS = {
    'Chờ tài xế': 'warning',
    'Đã nhận': 'info',
    'Đã đến điểm đón': 'info',
    'Đang di chuyển': 'warning',
    'Hoàn thành': 'success',
    'Đã hủy': 'danger',
}

DRIVER_STATUS_LABELS = {
    'ONLINE': 'Trực tuyến',
    'BUSY': 'Đang chạy cuốc',
    'OFFLINE': 'Ngoại tuyến',
}

DRIVER_STATUS_BADGE_VARIANTS = {
    'Trực tuyến': 'success',
    'Đang chạy cuốc': 'warning',
    'Ngoại tuyến': 'danger',
}


# ==============================================================================
# BADGE ĐỘNG TRÊN SIDEBAR (UNFOLD)
# ==============================================================================
def pending_drivers_badge(request):
    count = DriverProfile.objects.filter(is_approved=False).count()
    return f"{count} chờ duyệt" if count > 0 else None


def active_rides_badge(request):
    count = Ride.objects.filter(status__in=Ride.ACTIVE_STATUSES).count()
    return str(count) if count > 0 else None


# ==============================================================================
# ĐỒNG BỘ GIAO DIỆN UNFOLD CHO AUTH & TOKEN BLACKLIST
# ==============================================================================
if admin.site.is_registered(User):
    admin.site.unregister(User)


@admin.register(User)
class GoXeUserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm
    list_fullwidth = True


if admin.site.is_registered(Group):
    admin.site.unregister(Group)


@admin.register(Group)
class GoXeGroupAdmin(BaseGroupAdmin, ModelAdmin):
    list_fullwidth = True


if admin.site.is_registered(OutstandingToken):
    admin.site.unregister(OutstandingToken)


@admin.register(OutstandingToken)
class GoXeOutstandingTokenAdmin(ModelAdmin):
    list_display = ('jti_short', 'user', 'created_at_display', 'expires_at_display')
    search_fields = ('user__username', 'jti')
    readonly_fields = ('id', 'user', 'jti', 'token', 'created_at', 'expires_at')
    list_fullwidth = True
    list_per_page = 25
    ordering = ('-created_at',)

    @display(description="Mã JTI")
    def jti_short(self, obj):
        return f"{obj.jti[:12]}..." if obj.jti else "—"

    @display(description="Tạo lúc", ordering="created_at")
    def created_at_display(self, obj):
        return timezone.localtime(obj.created_at).strftime("%d/%m/%Y %H:%M") if obj.created_at else "—"

    @display(description="Hết hạn lúc", ordering="expires_at")
    def expires_at_display(self, obj):
        return timezone.localtime(obj.expires_at).strftime("%d/%m/%Y %H:%M") if obj.expires_at else "—"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


if admin.site.is_registered(BlacklistedToken):
    admin.site.unregister(BlacklistedToken)


@admin.register(BlacklistedToken)
class GoXeBlacklistedTokenAdmin(ModelAdmin):
    list_display = ('id', 'token_user', 'blacklisted_at_display')
    search_fields = ('token__user__username', 'token__jti')
    readonly_fields = ('id', 'token', 'blacklisted_at')
    list_fullwidth = True
    list_per_page = 25
    ordering = ('-blacklisted_at',)

    @display(description="Người dùng")
    def token_user(self, obj):
        return obj.token.user if obj.token and obj.token.user else "—"

    @display(description="Thu hồi lúc", ordering="blacklisted_at")
    def blacklisted_at_display(self, obj):
        return timezone.localtime(obj.blacklisted_at).strftime("%d/%m/%Y %H:%M") if obj.blacklisted_at else "—"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# ==============================================================================
# BỘ LỌC TÙY CHỈNH (100% TIẾNG VIỆT)
# ==============================================================================
class CreatedDateFilter(admin.SimpleListFilter):
    title = 'thời gian tạo'
    parameter_name = 'created_period'

    def lookups(self, request, model_admin):
        return [
            ('today', 'Hôm nay'),
            ('7days', '7 ngày qua'),
            ('month', 'Tháng này'),
            ('year', 'Năm nay'),
        ]

    def queryset(self, request, queryset):
        now = timezone.localtime(timezone.now())
        val = self.value()
        if val == 'today':
            return queryset.filter(created_at__date=now.date())
        if val == '7days':
            return queryset.filter(created_at__gte=now - timedelta(days=7))
        if val == 'month':
            return queryset.filter(created_at__year=now.year, created_at__month=now.month)
        if val == 'year':
            return queryset.filter(created_at__year=now.year)
        return queryset


class ApprovalStatusFilter(admin.SimpleListFilter):
    title = 'trạng thái duyệt'
    parameter_name = 'approved'

    def lookups(self, request, model_admin):
        return [
            ('yes', 'Đã duyệt'),
            ('no', 'Chờ duyệt'),
        ]

    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.filter(is_approved=True)
        if self.value() == 'no':
            return queryset.filter(is_approved=False)
        return queryset


class DriverStatusFilter(admin.SimpleListFilter):
    title = 'trạng thái hoạt động'
    parameter_name = 'driver_status'

    def lookups(self, request, model_admin):
        return [
            ('ONLINE', 'Trực tuyến'),
            ('BUSY', 'Đang chạy cuốc'),
            ('OFFLINE', 'Ngoại tuyến'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(status=self.value())
        return queryset


class ActiveRuleFilter(admin.SimpleListFilter):
    title = 'trạng thái áp dụng'
    parameter_name = 'active_rule'

    def lookups(self, request, model_admin):
        return [
            ('yes', 'Đang hoạt động'),
            ('no', 'Đang tạm tắt'),
        ]

    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.filter(is_active=True)
        if self.value() == 'no':
            return queryset.filter(is_active=False)
        return queryset


class RouteModeFilter(admin.SimpleListFilter):
    title = 'loại phương tiện'
    parameter_name = 'route_mode'

    def lookups(self, request, model_admin):
        return [
            ('motorcycle', 'Xe máy (motorcycle)'),
            ('drive', 'Ô tô (drive)'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(mode=self.value())
        return queryset


class RouteProviderFilter(admin.SimpleListFilter):
    title = 'nguồn bản đồ'
    parameter_name = 'route_provider'

    def lookups(self, request, model_admin):
        return [
            ('geoapify', 'Geoapify'),
            ('straight_line', 'Đường thẳng ước lượng'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(provider=self.value())
        return queryset


class RideStatusFilter(admin.SimpleListFilter):
    title = 'trạng thái chuyến'
    parameter_name = 'status'

    def lookups(self, request, model_admin):
        return [
            ('PENDING', 'Chờ tài xế'),
            ('ACCEPTED', 'Đã nhận'),
            ('ARRIVED', 'Đã đến điểm đón'),
            ('IN_PROGRESS', 'Đang di chuyển'),
            ('COMPLETED', 'Hoàn thành'),
            ('CANCELLED', 'Đã hủy'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(status=self.value())
        return queryset


class VehicleTypeFilter(admin.SimpleListFilter):
    title = 'loại dịch vụ'
    parameter_name = 'vehicle_type'

    def lookups(self, request, model_admin):
        return [
            ('bike', 'GoBike'),
            ('car4', 'GoCar 4 chỗ'),
            ('car7', 'GoCar 7 chỗ'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(vehicle_type=self.value())
        return queryset


class FareRangeFilter(admin.SimpleListFilter):
    title = 'khoảng giá cước'
    parameter_name = 'fare_range'

    def lookups(self, request, model_admin):
        return [
            ('low', 'Dưới 50.000 ₫'),
            ('medium', '50.000 ₫ – 100.000 ₫'),
            ('high', 'Trên 100.000 ₫'),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if val == 'low':
            return queryset.filter(fare__lt=50000)
        elif val == 'medium':
            return queryset.filter(fare__gte=50000, fare__lte=100000)
        elif val == 'high':
            return queryset.filter(fare__gt=100000)
        return queryset


class DistanceFilter(admin.SimpleListFilter):
    title = 'quãng đường'
    parameter_name = 'distance'

    def lookups(self, request, model_admin):
        return [
            ('short', 'Ngắn (< 5 km)'),
            ('long', 'Dài (≥ 5 km)'),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if val == 'short':
            return queryset.filter(distance_m__lt=5000)
        elif val == 'long':
            return queryset.filter(distance_m__gte=5000)
        return queryset


class PaymentMethodFilter(admin.SimpleListFilter):
    title = 'thanh toán'
    parameter_name = 'payment_method'

    def lookups(self, request, model_admin):
        return [
            ('cash', 'Tiền mặt'),
            ('wallet', 'Ví điện tử'),
            ('card', 'Thẻ ngân hàng'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(payment_method=self.value())
        return queryset


class RatingFilter(admin.SimpleListFilter):
    title = 'đánh giá'
    parameter_name = 'rating'

    def lookups(self, request, model_admin):
        return [
            ('5', '5 sao'),
            ('4', '4 sao'),
            ('3', '3 sao'),
            ('2', '2 sao'),
            ('1', '1 sao'),
            ('unrated', 'Chưa đánh giá'),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if val in ('1', '2', '3', '4', '5'):
            return queryset.filter(rating=int(val))
        elif val == 'unrated':
            return queryset.filter(rating__isnull=True)
        return queryset


# Tương thích ngược với test suite hiện có
BadRatingFilter = RatingFilter


# ==============================================================================
# 0. BẢNG GIÁ DỊCH VỤ (FareRule)
# ==============================================================================
@admin.register(FareRule)
class FareRuleAdmin(ModelAdmin):
    list_display = (
        'display_name_col',
        'vehicle_type_col',
        'base_fare',
        'base_km',
        'per_km',
        'minimum_fare',
        'commission_percent',
        'is_active',
    )
    list_editable = (
        'base_fare',
        'base_km',
        'per_km',
        'minimum_fare',
        'commission_percent',
        'is_active',
    )
    list_filter = (ActiveRuleFilter, VehicleTypeFilter)
    search_fields = ('display_name', 'vehicle_type')
    readonly_fields = ('id', 'created_at', 'updated_at')
    list_fullwidth = True
    compressed_fields = True
    ordering = ('base_fare',)

    @display(description="Tên dịch vụ", ordering="display_name")
    def display_name_col(self, obj):
        return obj.display_name

    @display(description="Loại xe", ordering="vehicle_type")
    def vehicle_type_col(self, obj):
        return VEHICLE_TYPE_LABELS.get(obj.vehicle_type, obj.get_vehicle_type_display())

    fieldsets = (
        ("Thông tin dịch vụ", {
            'fields': ('display_name', 'vehicle_type', 'seats', 'is_active'),
        }),
        ("Cấu hình giá cước & Chiết khấu", {
            'fields': ('base_fare', 'base_km', 'per_km', 'minimum_fare', 'commission_percent'),
        }),
        ("Thông tin hệ thống", {
            'fields': ('id', 'created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )


# ==============================================================================
# 1. QUẢN LÝ KHÁCH HÀNG (Customer)
# ==============================================================================
if admin.site.is_registered(Customer):
    admin.site.unregister(Customer)


@admin.register(Customer)
class CustomerAdmin(ModelAdmin):
    """
    Quản lý hồ sơ khách hàng GoXe.
    """
    list_display = ('short_id', 'full_name_display', 'phone_display', 'user_display', 'created_at_display')
    search_fields = ('full_name', 'phone', 'user__username', 'user__email')
    list_filter = (CreatedDateFilter,)
    readonly_fields = ('id', 'created_at', 'updated_at')
    list_fullwidth = True
    list_per_page = 20
    ordering = ('-created_at',)

    @display(description="Mã KH")
    def short_id(self, obj):
        return str(obj.id).split('-')[0].upper() if obj.id else ""

    @display(description="Họ và tên", ordering="full_name")
    def full_name_display(self, obj):
        return obj.full_name

    @display(description="Số điện thoại", ordering="phone")
    def phone_display(self, obj):
        return obj.phone

    @display(description="Tài khoản", ordering="user__username")
    def user_display(self, obj):
        return obj.user.username if obj.user else "—"

    @display(description="Ngày tạo", ordering="created_at")
    def created_at_display(self, obj):
        return timezone.localtime(obj.created_at).strftime("%d/%m/%Y %H:%M") if obj.created_at else "—"

    fieldsets = (
        ("Tài khoản liên kết", {
            'fields': ('user', 'id'),
        }),
        ("Thông tin cá nhân", {
            'fields': ('full_name', 'phone'),
        }),
        ("Mốc thời gian", {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )


# ==============================================================================
# 2. QUẢN LÝ TÀI XẾ (DriverProfile)
# ==============================================================================
if admin.site.is_registered(DriverProfile):
    admin.site.unregister(DriverProfile)


class RideOfferInline(TabularInline):
    model = RideOffer
    extra = 0
    can_delete = False
    verbose_name = "Lời mời nhận cuốc"
    verbose_name_plural = "Lịch sử đẩy cuốc cho tài xế"
    fields = ('driver', 'status', 'distance_m', 'created_at', 'expires_at', 'responded_at')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(DriverProfile)
class DriverProfileAdmin(ModelAdmin):
    """
    Quản lý hồ sơ tài xế, phương tiện và phê duyệt hoạt động.
    """
    list_display = (
        'short_id',
        'full_name_display',
        'phone_display',
        'vehicle_plate_display',
        'vehicle_type_badge',
        'is_approved_badge',
        'status_badge',
        'rating_display',
    )
    list_filter = (ApprovalStatusFilter, DriverStatusFilter, VehicleTypeFilter, CreatedDateFilter)
    search_fields = (
        'full_name',
        'phone',
        'vehicle_plate',
        'license_number',
        'vehicle_name',
        'user__username',
    )
    readonly_fields = (
        'id',
        'created_at',
        'updated_at',
        'location_updated_at',
        'current_latitude',
        'current_longitude',
        'current_heading',
        'rating',
    )
    list_fullwidth = True
    compressed_fields = True
    list_per_page = 20
    ordering = ('-created_at',)
    actions = ['approve_selected_drivers', 'unapprove_drivers']

    # --- Actions ---
    @admin.action(description="✓ Phê duyệt các tài xế đã chọn")
    def approve_selected_drivers(self, request, queryset):
        """Phê duyệt tài xế đang chờ duyệt và đặt trạng thái ban đầu về OFFLINE."""
        pending_drivers = queryset.filter(is_approved=False)
        count = pending_drivers.count()

        if count > 0:
            pending_drivers.update(is_approved=True, status='OFFLINE')
            self.message_user(
                request,
                f"Thành công: Đã phê duyệt {count} tài xế. Họ đã có thể bật trực tuyến nhận cuốc.",
                messages.SUCCESS,
            )
        else:
            self.message_user(
                request,
                "Không có tài xế nào được duyệt. Các tài xế đã chọn có thể đã được duyệt trước đó.",
                messages.WARNING,
            )

    @admin.action(description="✕ Hủy duyệt các tài xế đã chọn")
    def unapprove_drivers(self, request, queryset):
        """Thu hồi quyền duyệt tài xế và tự động đưa tài xế đang trực tuyến về ngoại tuyến."""
        approved_drivers = queryset.filter(is_approved=True)
        count = approved_drivers.count()
        if count > 0:
            approved_drivers.filter(status='ONLINE').update(status='OFFLINE')
            approved_drivers.update(is_approved=False)
            self.message_user(
                request,
                f"Đã hủy duyệt {count} tài xế (các tài xế đang trực tuyến đã chuyển về ngoại tuyến).",
                messages.WARNING,
            )
        else:
            self.message_user(
                request,
                "Không có tài xế nào thay đổi. Các tài xế đã chọn hiện chưa được duyệt.",
                messages.INFO,
            )

    # --- Hiển thị cột (100% tiếng Việt) ---
    @display(description="Mã TX")
    def short_id(self, obj):
        return str(obj.id).split('-')[0].upper() if obj.id else ""

    @display(description="Họ và tên", ordering="full_name")
    def full_name_display(self, obj):
        return obj.full_name

    @display(description="Số điện thoại", ordering="phone")
    def phone_display(self, obj):
        return obj.phone

    @display(description="Biển số xe", ordering="vehicle_plate")
    def vehicle_plate_display(self, obj):
        return obj.vehicle_plate or "—"

    @display(description="Loại dịch vụ", ordering="vehicle_type")
    def vehicle_type_badge(self, obj):
        return VEHICLE_TYPE_LABELS.get(obj.vehicle_type, obj.get_vehicle_type_display())

    @display(description="Đã duyệt", boolean=True, ordering="is_approved")
    def is_approved_badge(self, obj):
        return obj.is_approved

    @display(description="Trạng thái", ordering="status", label=DRIVER_STATUS_BADGE_VARIANTS)
    def status_badge(self, obj):
        return DRIVER_STATUS_LABELS.get(obj.status, obj.get_status_display())

    @display(description="Đánh giá", ordering="rating")
    def rating_display(self, obj):
        rating_str = f"{obj.rating:.1f}" if obj.rating is not None else "—"
        return format_html('<span style="white-space: nowrap;">⭐ <strong>{}</strong></span>', rating_str)

    fieldsets = (
        ("Tài khoản & Hồ sơ cá nhân", {
            'fields': ('user', 'full_name', 'phone', 'license_number'),
        }),
        ("Thông tin phương tiện", {
            'fields': ('vehicle_plate', 'vehicle_type', 'vehicle_name'),
        }),
        ("Trạng thái hoạt động & Xác minh", {
            'fields': ('is_approved', 'status', 'rating'),
        }),
        ("Tọa độ GPS thời gian thực", {
            'fields': (('current_latitude', 'current_longitude', 'current_heading'), 'location_updated_at'),
            'classes': ('collapse',),
        }),
        ("Thông tin hệ thống", {
            'fields': ('id', 'created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )


# ==============================================================================
# 3. QUẢN LÝ CHUYẾN ĐI (Ride)
# ==============================================================================
@admin.register(Ride)
class RideAdmin(ModelAdmin):
    """
    Quản lý chuyến đi, khóa dữ liệu tài chính/đánh giá và hỗ trợ xuất CSV.
    """
    list_display = (
        'short_id',
        'customer_display',
        'driver_display',
        'get_vehicle_type_display',
        'status_badge',
        'fare_display',
        'commission_display',
        'driver_earning_display',
        'rating_display',
        'created_at_display',
    )
    list_filter = (
        RideStatusFilter,
        VehicleTypeFilter,
        FareRangeFilter,
        DistanceFilter,
        RatingFilter,
        PaymentMethodFilter,
        CreatedDateFilter,
    )
    search_fields = (
        'customer__username',
        'customer__customer__full_name',
        'driver__full_name',
        'driver__phone',
        'pickup_address',
        'dropoff_address',
        'id',
    )
    raw_id_fields = ('customer', 'driver', 'route', 'approach_route')
    date_hierarchy = 'created_at'
    list_fullwidth = True
    compressed_fields = True
    list_per_page = 20
    ordering = ('-created_at',)
    actions = ['export_selected_rides_to_csv']
    inlines = [RideOfferInline]

    # Khóa các trường tài chính, tuyến đường và đánh giá của khách hàng
    readonly_fields = (
        'id',
        'created_at',
        'updated_at',
        'fare',
        'commission_percent',
        'commission',
        'driver_earning',
        'distance_m',
        'duration_s',
        'dispatched_at',
        'route',
        'approach_route',
        'rating',
        'rating_comment',
    )

    fieldsets = (
        ("Thông tin chung", {
            'fields': ('customer', 'driver', 'vehicle_type', 'status', 'payment_method'),
        }),
        ("Địa điểm & Tọa độ", {
            'fields': (
                ('pickup_address', 'pickup_lat', 'pickup_lng'),
                ('dropoff_address', 'dropoff_lat', 'dropoff_lng'),
            ),
        }),
        ("Tuyến đường & Tài chính", {
            'fields': (
                'distance_m', 'duration_s', 'fare', 'commission_percent', 'commission',
                'driver_earning', 'route', 'approach_route',
            ),
        }),
        ("Mốc thời gian & Hủy chuyến", {
            'classes': ('collapse',),
            'fields': (
                'dispatched_at',
                'accepted_at',
                'arrived_at',
                'started_at',
                'completed_at',
                'cancelled_at',
                'cancelled_by',
                'cancel_reason',
            ),
        }),
        ("Đánh giá của khách hàng", {
            'classes': ('collapse',),
            'fields': ('rating', 'rating_comment'),
        }),
    )

    # --- Hiển thị cột (đặt tên khác tên field của model để Django luôn dùng bản Việt hóa) ---
    @display(description="Mã chuyến")
    def short_id(self, obj):
        if not obj.id:
            return ""
        return str(obj.id).split('-')[0].upper()

    @display(description="Khách hàng", ordering="customer__username")
    def customer_display(self, obj):
        if not obj.customer:
            return "—"
        profile = getattr(obj.customer, 'customer', None)
        if profile and profile.full_name:
            return profile.full_name
        return obj.customer.username

    @display(description="Tài xế", ordering="driver__full_name")
    def driver_display(self, obj):
        if obj.driver:
            return obj.driver.full_name or obj.driver.phone
        return "—"

    @display(description="Trạng thái", ordering="status", label=RIDE_STATUS_BADGE_VARIANTS)
    def status_badge(self, obj):
        return RIDE_STATUS_LABELS.get(obj.status, obj.status)

    @display(description="Giá cước", ordering="fare")
    def fare_display(self, obj):
        if obj.fare is None:
            return "0 ₫"
        return format_html('<span style="white-space: nowrap; font-weight: 600;">{} ₫</span>', f"{obj.fare:,.0f}")

    @display(description="Phí nền tảng", ordering="commission")
    def commission_display(self, obj):
        """Hiển thị '—' cho chuyến đã hủy hoặc chưa có tài xế nhận."""
        if obj.status in ('CANCELLED', 'PENDING') or obj.commission is None:
            return "—"
        return format_html('<span style="white-space: nowrap;">{} ₫</span>', f"{obj.commission:,.0f}")

    @display(description="Tài xế nhận", ordering="driver_earning")
    def driver_earning_display(self, obj):
        if obj.status in ('CANCELLED', 'PENDING') or obj.driver_earning is None:
            return "—"
        return format_html('<span style="white-space: nowrap;">{} ₫</span>', f"{obj.driver_earning:,.0f}")

    @display(description="Dịch vụ", ordering="vehicle_type")
    def get_vehicle_type_display(self, obj):
        return VEHICLE_TYPE_LABELS.get(obj.vehicle_type, obj.get_vehicle_type_display())

    @display(description="Đánh giá", ordering="rating")
    def rating_display(self, obj):
        if obj.rating:
            return format_html('<span style="white-space: nowrap;">⭐ <strong>{}</strong></span>', obj.rating)
        return "—"

    @display(description="Thời gian", ordering="created_at")
    def created_at_display(self, obj):
        if not obj.created_at:
            return "—"
        return format_html(
            '<span style="white-space: nowrap;">{}</span>',
            timezone.localtime(obj.created_at).strftime("%d/%m %H:%M"),
        )

    @admin.action(description="Xuất các chuyến đã chọn ra file CSV")
    def export_selected_rides_to_csv(self, request, queryset):
        """
        Xuất danh sách chuyến đi ra file CSV chuẩn UTF-8 BOM (100% thuần Python)
        để Excel mở tiếng Việt chính xác và hỗ trợ tính SUM trực tiếp trên các cột số.
        """
        timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="goxe_rides_{timestamp}.csv"'

        # Ghi UTF-8 BOM để Microsoft Excel hiển thị chuẩn dấu tiếng Việt
        response.write('\ufeff'.encode('utf-8'))

        writer = csv.writer(response)
        writer.writerow([
            "Ride ID",
            "Created At",
            "Completed At",
            "Customer Name",
            "Customer Phone",
            "Driver Name",
            "Driver Phone",
            "Vehicle Plate",
            "Vehicle Type",
            "Pickup Address",
            "Dropoff Address",
            "Distance (km)",
            "Fare (VND)",
            "Commission (VND)",
            "Driver Earning (VND)",
            "Payment Method",
            "Status",
            "Rating",
            "Customer Feedback",
        ])

        rides = queryset.select_related('customer', 'customer__customer', 'driver')
        for ride in rides:
            customer_name = ""
            customer_phone = ""
            if ride.customer:
                customer_profile = getattr(ride.customer, 'customer', None)
                if customer_profile:
                    customer_name = customer_profile.full_name
                    customer_phone = customer_profile.phone
                else:
                    customer_name = ride.customer.get_full_name() or ride.customer.username

            driver_name = ride.driver.full_name if ride.driver else ""
            driver_phone = ride.driver.phone if ride.driver else ""
            driver_plate = ride.driver.vehicle_plate if ride.driver else ""

            distance_km = f"{ride.distance_m / 1000:.2f}" if ride.distance_m else "0"
            created_str = ride.created_at.strftime("%Y-%m-%d %H:%M:%S") if ride.created_at else ""
            completed_str = ride.completed_at.strftime("%Y-%m-%d %H:%M:%S") if ride.completed_at else ""

            vehicle_type_str = VEHICLE_TYPE_LABELS.get(ride.vehicle_type, ride.get_vehicle_type_display())
            status_str = RIDE_STATUS_LABELS.get(ride.status, ride.status)
            commission_val = 0 if ride.status == 'CANCELLED' else (ride.commission or 0)
            earning_val = 0 if ride.status == 'CANCELLED' else (ride.driver_earning or 0)

            writer.writerow([
                str(ride.id),
                created_str,
                completed_str,
                customer_name,
                customer_phone,
                driver_name,
                driver_phone,
                driver_plate,
                vehicle_type_str,
                ride.pickup_address,
                ride.dropoff_address,
                distance_km,
                ride.fare,
                commission_val,
                earning_val,
                ride.payment_method.capitalize() if ride.payment_method else "",
                status_str,
                ride.rating if ride.rating is not None else "",
                ride.rating_comment or "",
            ])

        return response


# ==============================================================================
# 4. CACHE TUYẾN ĐƯỜNG (Route)
# ==============================================================================
@admin.register(Route)
class RouteAdmin(ModelAdmin):
    """
    Quản lý cache tuyến đường Geoapify.
    """
    list_display = ('mode_display', 'distance_display', 'duration_display', 'provider_badge', 'created_at_display')
    list_filter = (RouteModeFilter, RouteProviderFilter, CreatedDateFilter)
    readonly_fields = ('geometry', 'id', 'created_at', 'updated_at')
    list_fullwidth = True
    list_per_page = 20
    ordering = ('-created_at',)

    @display(description="Loại đường", ordering="mode")
    def mode_display(self, obj):
        return {'motorcycle': 'Xe máy', 'drive': 'Ô tô'}.get(obj.mode, obj.mode)

    @display(description="Quãng đường", ordering="distance_m")
    def distance_display(self, obj):
        return f"{obj.distance_m / 1000:.1f} km" if obj.distance_m else "0 km"

    @display(description="Thời lượng", ordering="duration_s")
    def duration_display(self, obj):
        if not obj.duration_s:
            return "0 phút"
        mins = max(1, round(obj.duration_s / 60))
        return f"~{mins} phút"

    @display(
        description="Nguồn bản đồ",
        ordering="provider",
        label={'Geoapify': 'success', 'Đường thẳng ước lượng': 'warning'},
    )
    def provider_badge(self, obj):
        return {'geoapify': 'Geoapify', 'straight_line': 'Đường thẳng ước lượng'}.get(obj.provider, obj.provider)

    @display(description="Ngày tạo", ordering="created_at")
    def created_at_display(self, obj):
        return timezone.localtime(obj.created_at).strftime("%d/%m/%Y %H:%M") if obj.created_at else "—"


# ==============================================================================
# 5. THỐNG KÊ & BÁO CÁO DOANH THU (100% THUẦN PYTHON)
# ==============================================================================
class RideSummaryChangeList(ChangeList):
    """
    Tổng hợp số chuyến, tỷ lệ hoàn thành/hủy, doanh thu, phí nền tảng
    và thu nhập tài xế theo từng loại dịch vụ bằng Django ORM.
    """
    def get_results(self, request):
        super().get_results(request)
        grouped = self.queryset.values('vehicle_type').annotate(
            total_rides=Count('id'),
            completed_rides=Count('id', filter=Q(status='COMPLETED')),
            cancelled_rides=Count('id', filter=Q(status='CANCELLED')),
            active_rides=Count('id', filter=Q(status__in=['ACCEPTED', 'ARRIVED', 'IN_PROGRESS'])),
            total_revenue=Coalesce(Sum('fare', filter=Q(status='COMPLETED')), Value(0)),
            total_commission=Coalesce(Sum('commission', filter=Q(status='COMPLETED')), Value(0)),
            total_driver_earning=Coalesce(Sum('driver_earning', filter=Q(status='COMPLETED')), Value(0)),
        ).order_by('vehicle_type')

        results = []
        for row in grouped:
            obj = RideSummary(
                id=row['vehicle_type'],
                vehicle_type=row['vehicle_type'],
            )
            obj.total_rides = row['total_rides']
            obj.completed_rides = row['completed_rides']
            obj.cancelled_rides = row['cancelled_rides']
            obj.active_rides = row['active_rides']
            obj.total_revenue = row['total_revenue']
            obj.total_commission = row['total_commission']
            obj.total_driver_earning = row['total_driver_earning']
            results.append(obj)

        self.result_list = results
        self.result_count = len(results)
        self.can_show_all = False
        self.multi_page = False
        self.paginator = self.model_admin.get_paginator(request, results, 100)


@admin.register(RideSummary)
class RideSummaryAdmin(ModelAdmin):
    """
    Dashboard phân tích vận hành & doanh thu (100% thuần Python).
    """
    list_display = (
        'service_badge',
        'total_rides_count',
        'completed_rides_count',
        'active_rides_count',
        'cancelled_rides_count',
        'revenue_display',
        'commission_summary_display',
        'driver_earning_summary_display',
    )
    list_display_links = None
    list_filter = (VehicleTypeFilter, CreatedDateFilter)
    date_hierarchy = 'created_at'
    list_fullwidth = True

    def get_changelist(self, request, **kwargs):
        return RideSummaryChangeList

    @display(description="Dịch vụ", ordering="vehicle_type")
    def service_badge(self, obj):
        label = VEHICLE_TYPE_LABELS.get(obj.vehicle_type, obj.get_vehicle_type_display())
        url = reverse('admin:core_ride_changelist') + f'?vehicle_type={obj.vehicle_type}'
        return format_html(
            '<a href="{}" style="font-weight: 600; text-decoration: none; white-space: nowrap;" '
            'title="Xem chi tiết các chuyến {}">{} &rarr;</a>',
            url,
            label,
            label,
        )

    @display(description="Tổng chuyến")
    def total_rides_count(self, obj):
        return obj.total_rides

    @display(description="Hoàn thành")
    def completed_rides_count(self, obj):
        return format_html('<span style="color: #16a34a; font-weight: 700;">{}</span>', obj.completed_rides)

    @display(description="Đang chạy")
    def active_rides_count(self, obj):
        return format_html('<span style="color: #0284c7; font-weight: 700;">{}</span>', obj.active_rides)

    @display(description="Đã hủy")
    def cancelled_rides_count(self, obj):
        return format_html('<span style="color: #dc2626; font-weight: 700;">{}</span>', obj.cancelled_rides)

    @display(description="Tổng doanh thu")
    def revenue_display(self, obj):
        revenue_val = obj.total_revenue or 0
        revenue_str = f"{revenue_val:,.0f} ₫"
        return format_html(
            '<strong style="font-size: 13px; color: #16a34a; white-space: nowrap;">{}</strong>',
            revenue_str,
        )

    @display(description="Phí nền tảng")
    def commission_summary_display(self, obj):
        commission_val = obj.total_commission or 0
        commission_str = f"{commission_val:,.0f} ₫"
        return format_html(
            '<strong style="font-size: 13px; color: #d97706; white-space: nowrap;">{}</strong>',
            commission_str,
        )

    @display(description="Thu nhập tài xế")
    def driver_earning_summary_display(self, obj):
        earning_val = obj.total_driver_earning or 0
        earning_str = f"{earning_val:,.0f} ₫"
        return format_html(
            '<strong style="font-size: 13px; color: #0284c7; white-space: nowrap;">{}</strong>',
            earning_str,
        )

    # Khóa quyền thêm/sửa/xóa vì đây là màn hình báo cáo tổng hợp
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def change_view(self, request, object_id, form_url='', extra_context=None):
        return redirect(reverse('admin:core_ridesummary_changelist'))
