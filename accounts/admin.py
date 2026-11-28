from django.contrib import admin, messages
from django.utils import timezone
from unfold.admin import ModelAdmin
from unfold.decorators import display

from core.models import DriverProfile
from .models import Customer, PhoneOTP


# Việt hóa nhãn hiển thị Admin tại runtime (không làm phát sinh migration)
Customer._meta.verbose_name = "Khách hàng"
Customer._meta.verbose_name_plural = "Khách hàng"
PhoneOTP._meta.verbose_name = "Mã OTP"
PhoneOTP._meta.verbose_name_plural = "Nhật ký mã OTP"


class OTPPurposeFilter(admin.SimpleListFilter):
    title = 'mục đích'
    parameter_name = 'purpose'

    def lookups(self, request, model_admin):
        return [
            ('register', 'Đăng ký'),
            ('reset_password', 'Đặt lại mật khẩu'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(purpose=self.value())
        return queryset


class OTPRoleFilter(admin.SimpleListFilter):
    title = 'vai trò'
    parameter_name = 'role'

    def lookups(self, request, model_admin):
        return [
            ('customer', 'Khách hàng'),
            ('driver', 'Tài xế'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(role=self.value())
        return queryset


class CustomerAdmin(ModelAdmin):
    list_display = ('user', 'full_name', 'phone', 'created_at')
    search_fields = ('full_name', 'phone', 'user__username')
    readonly_fields = ('id', 'created_at', 'updated_at')


class DriverProfileAdmin(ModelAdmin):
    list_display = (
        'full_name',
        'phone',
        'vehicle_plate',
        'vehicle_type',
        'is_approved',
        'status',
        'rating',
    )
    list_filter = ('is_approved', 'status', 'vehicle_type')
    search_fields = ('full_name', 'phone', 'vehicle_plate', 'license_number')
    readonly_fields = ('rating',)
    actions = ['approve_selected_drivers']

    @admin.action(description="✓ Phê duyệt các Tài xế đã chọn")
    def approve_selected_drivers(self, request, queryset):
        pending_drivers = queryset.filter(is_approved=False)
        count = pending_drivers.count()

        if count > 0:
            pending_drivers.update(is_approved=True, status='OFFLINE')
            self.message_user(
                request,
                f"Thành công: Đã phê duyệt {count} tài xế. Họ đã có thể bắt đầu nhận cuốc.",
                messages.SUCCESS,
            )
        else:
            self.message_user(
                request,
                "Không có tài xế nào được duyệt. Các tài xế bạn chọn có thể đã được duyệt từ trước.",
                messages.WARNING,
            )


@admin.register(PhoneOTP)
class PhoneOTPAdmin(ModelAdmin):
    list_display = (
        'phone_display',
        'purpose_badge',
        'role_badge',
        'attempts_display',
        'created_at_display',
        'expires_at_display',
        'consumed_at_display',
    )
    list_filter = (OTPPurposeFilter, OTPRoleFilter)
    search_fields = ('phone',)
    exclude = ('code_hash',)
    readonly_fields = (
        'id', 'phone', 'purpose', 'role', 'expires_at', 'attempts', 'consumed_at', 'created_at', 'updated_at',
    )
    list_fullwidth = True
    list_per_page = 25
    ordering = ('-created_at',)

    @display(description="Số điện thoại", ordering="phone")
    def phone_display(self, obj):
        return obj.phone

    @display(
        description="Mục đích",
        ordering="purpose",
        label={'Đăng ký': 'info', 'Đặt lại mật khẩu': 'warning'},
    )
    def purpose_badge(self, obj):
        return {'register': 'Đăng ký', 'reset_password': 'Đặt lại mật khẩu'}.get(obj.purpose, obj.purpose)

    @display(
        description="Vai trò",
        ordering="role",
        label={'Khách hàng': 'success', 'Tài xế': 'info'},
    )
    def role_badge(self, obj):
        return {'customer': 'Khách hàng', 'driver': 'Tài xế'}.get(obj.role, obj.role)

    @display(description="Số lần thử", ordering="attempts")
    def attempts_display(self, obj):
        return obj.attempts

    @display(description="Tạo lúc", ordering="created_at")
    def created_at_display(self, obj):
        return timezone.localtime(obj.created_at).strftime("%d/%m/%Y %H:%M") if obj.created_at else "—"

    @display(description="Hết hạn lúc", ordering="expires_at")
    def expires_at_display(self, obj):
        return timezone.localtime(obj.expires_at).strftime("%d/%m/%Y %H:%M") if obj.expires_at else "—"

    @display(description="Đã dùng lúc", ordering="consumed_at")
    def consumed_at_display(self, obj):
        return timezone.localtime(obj.consumed_at).strftime("%d/%m/%Y %H:%M") if obj.consumed_at else "Chưa dùng"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


if not admin.site.is_registered(Customer):
    admin.site.register(Customer, CustomerAdmin)

if not admin.site.is_registered(DriverProfile):
    admin.site.register(DriverProfile, DriverProfileAdmin)
