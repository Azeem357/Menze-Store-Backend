from rest_framework import serializers
from django.contrib.auth.models import User
from .models import Product, Order, OrderItem


# ── Auth ──────────────────────────────────────────────────────────────────────

class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=6)
    password2 = serializers.CharField(write_only=True, label='Confirm password')

    class Meta:
        model = User
        fields = ['username', 'email', 'password', 'password2']

    def validate(self, data):
        if data['password'] != data['password2']:
            raise serializers.ValidationError({'password': 'Passwords do not match.'})
        return data

    def create(self, validated_data):
        validated_data.pop('password2')
        user = User.objects.create_user(**validated_data)
        return user


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'email']


# ── Product ───────────────────────────────────────────────────────────────────

class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ['id', 'name', 'description', 'price', 'stock', 'image', 'created_at']


# ── Order ─────────────────────────────────────────────────────────────────────

class OrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    subtotal = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = ['id', 'product', 'product_name', 'quantity', 'price', 'subtotal']

    def get_subtotal(self, obj):
        return obj.get_subtotal()


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    user = UserSerializer(read_only=True)

    class Meta:
        model = Order
        fields = [
            'id', 'user', 'status', 'total_price', 'items',
            'session_id', 'utm_source', 'utm_medium', 'utm_campaign',
            'campaign_id', 'created_at', 'updated_at',
        ]


# Used when creating an order (POST body)
class CreateOrderItemSerializer(serializers.Serializer):
    product_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class CreateOrderSerializer(serializers.Serializer):
    items = CreateOrderItemSerializer(many=True)
    session_id = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    utm_source = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    utm_medium = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    utm_campaign = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    campaign_id = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError('Order must have at least one item.')
        for item in items:
            try:
                product = Product.objects.get(id=item['product_id'])
            except Product.DoesNotExist:
                raise serializers.ValidationError(f"Product {item['product_id']} not found.")
            if product.stock < item['quantity']:
                raise serializers.ValidationError(
                    f"Not enough stock for '{product.name}'. Available: {product.stock}"
                )
        return items

    def create(self, validated_data):
        user = self.context['request'].user
        order = Order.objects.create(
            user=user,
            session_id=validated_data.get('session_id'),
            utm_source=validated_data.get('utm_source'),
            utm_medium=validated_data.get('utm_medium'),
            utm_campaign=validated_data.get('utm_campaign'),
            campaign_id=validated_data.get('campaign_id'),
        )
        for item_data in validated_data['items']:
            product = Product.objects.get(id=item_data['product_id'])
            OrderItem.objects.create(
                order=order,
                product=product,
                quantity=item_data['quantity'],
                price=product.price,
            )
            product.stock -= item_data['quantity']
            product.save()
        order.calculate_total()
        return order
