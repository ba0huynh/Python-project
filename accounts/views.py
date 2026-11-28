from rest_framework import generics, permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from core.serializers import DriverProfileSerializer

from django.conf import settings

from . import otp as otp_service
from .models import Customer
from .serializers import (
    CustomerRefreshSerializer, CustomerSerializer, DriverLoginSerializer, DriverProfileUpdateSerializer,
    DriverRegisterSerializer, LoginSerializer, LogoutSerializer, OTPRequestSerializer, RegisterSerializer,
    ResetPasswordSerializer, is_registered,
)
from .sms import SMSError


def auth_response(customer):
    refresh = RefreshToken.for_user(customer.user)
    return {
        'customer': CustomerSerializer(customer).data,
        'access': str(refresh.access_token),
        'refresh': str(refresh),
    }


class PublicAuthView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_scope = 'auth'


class OTPRequestView(PublicAuthView):
    """POST /api/auth/otp/request/ {phone, purpose: register|reset_password, role} -> SMS a 6-digit code."""
    throttle_scope = 'otp'

    def post(self, request):
        serializer = OTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        # For password reset, answer the same way whether or not the phone has an
        # account, but only send an SMS when it does (no account enumeration).
        send = data['purpose'] == 'register' or is_registered(data['phone'], data['role'])
        try:
            if send:
                otp_service.issue(data['phone'], data['purpose'], data['role'])
        except otp_service.OTPCooldown as exc:
            return Response(
                {'detail': f'Vui lòng đợi {exc.retry_after} giây trước khi gửi lại mã.',
                 'retry_after': exc.retry_after},
                status=status.HTTP_429_TOO_MANY_REQUESTS, headers={'Retry-After': str(exc.retry_after)},
            )
        except SMSError:
            return Response({'detail': 'Không gửi được tin nhắn. Vui lòng thử lại sau.'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({
            'detail': 'Mã xác thực đã được gửi qua SMS.',
            'expires_in': settings.OTP_TTL_SECONDS,
            'resend_in': settings.OTP_RESEND_SECONDS,
        })


class RegisterView(PublicAuthView):
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        customer = serializer.save()
        return Response(auth_response(customer), status=status.HTTP_201_CREATED)


class LoginView(PublicAuthView):
    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        return Response(auth_response(serializer.validated_data['customer']))


class RefreshView(TokenRefreshView):
    serializer_class = CustomerRefreshSerializer
    throttle_scope = 'auth'


class MeView(generics.RetrieveAPIView):
    serializer_class = CustomerSerializer

    def get_object(self):
        try:
            return self.request.user.customer
        except Customer.DoesNotExist:
            raise PermissionDenied('Tài khoản không phải khách hàng.')


def driver_auth_response(driver):
    refresh = RefreshToken.for_user(driver.user)
    return {
        'driver': DriverProfileSerializer(driver).data,
        'access': str(refresh.access_token),
        'refresh': str(refresh),
    }


class DriverRegisterView(PublicAuthView):
    def post(self, request):
        serializer = DriverRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        driver = serializer.save()
        return Response(driver_auth_response(driver), status=status.HTTP_201_CREATED)


class DriverLoginView(PublicAuthView):
    def post(self, request):
        serializer = DriverLoginSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        return Response(driver_auth_response(serializer.validated_data['driver']))


class DriverMeView(generics.RetrieveUpdateAPIView):
    def get_serializer_class(self):
        if self.request.method in ('PUT', 'PATCH'):
            return DriverProfileUpdateSerializer
        return DriverProfileSerializer

    def get_object(self):
        driver = getattr(self.request.user, 'driver_profile', None)
        if driver is None:
            raise PermissionDenied('Tài khoản không phải tài xế.')
        return driver

    def update(self, request, *args, **kwargs):
        driver = self.get_object()
        serializer = DriverProfileUpdateSerializer(driver, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        return Response(DriverProfileSerializer(updated).data)


class LogoutView(APIView):
    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data['refresh'])
            if str(token['user_id']) != str(request.user.pk):
                raise PermissionDenied('Token không thuộc tài khoản hiện tại.')
            token.blacklist()
        except TokenError:
            raise ValidationError({'refresh': 'Token không hợp lệ hoặc đã hết hạn.'})
        return Response(status=status.HTTP_204_NO_CONTENT)


class ResetPasswordView(PublicAuthView):
    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            {'detail': 'Đặt lại mật khẩu thành công. Vui lòng đăng nhập bằng mật khẩu mới.'},
            status=status.HTTP_200_OK,
        )
