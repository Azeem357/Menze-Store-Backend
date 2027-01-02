from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from datetime import timedelta
from rest_framework.permissions import AllowAny
from django.utils import timezone
from django.conf import settings
import requests
import logging

from .models import Product, Order, OrderItem
from .serializers import (
    RegisterSerializer,
    UserSerializer,
    ProductSerializer,
    OrderSerializer,
    CreateOrderSerializer,
)

logger = logging.getLogger(__name__)


def _send_plugin_webhook(order):
    webhook_url = getattr(
        settings,
        'MENZE_PLUGIN_ORDER_WEBHOOK_URL',
        '',
    )
    if not webhook_url:
        logger.warning(
            'MENZE_PLUGIN_ORDER_WEBHOOK_URL is not configured.'
        )
        return False
    payload = {
        'order_id': str(order.pk),
        'total_amount': str(order.total_price),
        'session_id': order.session_id,
        'user_id': str(order.user_id),
        'utm_source': order.utm_source,
        'utm_medium': order.utm_medium,
        'utm_campaign': order.utm_campaign,
        'campaign_id': order.campaign_id,
        'order_items': [
            {
                'product_id': item.product_id,
                'product_name': item.product.name,
                'quantity': item.quantity,
                'price': str(item.price),
            }
            for item in order.items.all()
        ],
        'occurred_at': order.created_at.isoformat(),
    }
    try:
        response = requests.post(
            webhook_url,
            json=payload,
            timeout=10,
        )
        response.raise_for_status()
        return True
    except requests.RequestException:
        logger.exception(
            'Menze plugin order webhook failed for order %s.',
            order.pk,
        )
        return False


# ── Auth ──────────────────────────────────────────────────────────────────────

class RegisterView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()
            refresh = RefreshToken.for_user(user)
            return Response({
                'user': UserSerializer(user).data,
                'refresh': str(refresh),
                'access': str(refresh.access_token),
            }, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


# ── Products ──────────────────────────────────────────────────────────────────

class ProductListView(generics.ListAPIView):
    queryset = Product.objects.all().order_by('-created_at')
    serializer_class = ProductSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        qs = super().get_queryset()
        search = self.request.query_params.get('search')
        if search:
            qs = qs.filter(name__icontains=search)
        return qs


class ProductDetailView(generics.RetrieveAPIView):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer
    permission_classes = [permissions.AllowAny]


# ── Orders ────────────────────────────────────────────────────────────────────

class OrderListCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        orders = Order.objects.filter(user=request.user).prefetch_related('items__product').order_by('-created_at')
        serializer = OrderSerializer(orders, many=True)
        return Response(serializer.data)

    def post(self, request):
        serializer = CreateOrderSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            order = serializer.save()
            webhook_sent = _send_plugin_webhook(order)
            response_data = OrderSerializer(order).data
            response_data['plugin_webhook_sent'] = webhook_sent
            return Response(response_data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class OrderDetailView(generics.RetrieveAPIView):
    serializer_class = OrderSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Order.objects.filter(user=self.request.user).prefetch_related('items__product')


class OrderCompleteView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        try:
            order = Order.objects.get(
                pk=pk,
                user=request.user,
            )
        except Order.DoesNotExist:
            return Response(
                {'error': 'Order not found'},
                status=status.HTTP_404_NOT_FOUND,
            )
        order.status = 'delivered'
        order.save(update_fields=['status', 'updated_at'])
        webhook_sent = _send_plugin_webhook(order)
        return Response({
            'success': True,
            'order_id': order.pk,
            'status': order.status,
            'plugin_webhook_sent': webhook_sent,
        })

from rest_framework.permissions import AllowAny

class OrderSyncView(APIView):
    permission_classes = [AllowAny]
    
    def get(self, request):
        six_months_ago = timezone.now() - timedelta(days=180)
        orders = Order.objects.filter(
            created_at__gte=six_months_ago,
            status='delivered'
        ).prefetch_related('items__product')
        
        data = []
        for order in orders:
            data.append({
                'order_id': order.id,
                'created_at': order.created_at.isoformat(),
                'total': str(order.total_price),
                'status': order.status,
                'customer_id': order.user_id,
                'user_id': order.user_id,
                'session_id': order.session_id,
                'utm_source': order.utm_source,
                'utm_medium': order.utm_medium,
                'utm_campaign': order.utm_campaign,
                'campaign_id': order.campaign_id,
                'items': [
                    {
                        'product_id': item.product_id,
                        'product_name': item.product.name,
                        'quantity': item.quantity,
                        'price': str(item.price),
                    }
                    for item in order.items.all()
                ]
            })
        return Response(data)