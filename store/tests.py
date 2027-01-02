from django.test import TestCase
from django.test import override_settings
from django.contrib.auth.models import User
from rest_framework.test import APIClient
from unittest.mock import patch

from .models import Order, OrderItem, Product


class OrderSyncViewTests(TestCase):
    def test_sync_includes_order_item_price_quantity_and_product(self):
        user = User.objects.create_user(username='customer')
        product = Product.objects.create(
            name='Test product',
            price='25.00',
            stock=0,
        )
        order = Order.objects.create(
            user=user,
            status='delivered',
            total_price='40.00',
        )
        OrderItem.objects.create(
            order=order,
            product=product,
            quantity=2,
            price='20.00',
        )

        response = APIClient().get('/api/orders/sync/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]['items'], [{
            'product_id': product.id,
            'product_name': 'Test product',
            'quantity': 2,
            'price': '20.00',
        }])


class OrderAttributionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='customer')
        self.product = Product.objects.create(
            name='Test Product',
            price=25,
            stock=10,
        )
        self.client.force_authenticate(user=self.user)

    def test_create_order_stores_attribution(self):
        response = self.client.post(
            '/api/orders/',
            data={
                'items': [{'product_id': self.product.pk, 'quantity': 1}],
                'session_id': 'session-1',
                'utm_source': 'instagram',
                'utm_medium': 'paid_social',
                'utm_campaign': 'instagram_winter_2026',
                'campaign_id': '46a56cba-29ef-4f15-90df-7529ceca32c2',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        order = Order.objects.get(pk=response.data['id'])
        self.assertEqual(order.session_id, 'session-1')
        self.assertEqual(order.utm_source, 'instagram')
        self.assertEqual(order.utm_campaign, 'instagram_winter_2026')
        self.assertEqual(
            order.campaign_id,
            '46a56cba-29ef-4f15-90df-7529ceca32c2',
        )

    def test_sync_returns_attribution(self):
        order = Order.objects.create(
            user=self.user,
            status='delivered',
            session_id='session-1',
            utm_source='instagram',
            utm_medium='paid_social',
            utm_campaign='instagram_winter_2026',
            campaign_id='46a56cba-29ef-4f15-90df-7529ceca32c2',
            total_price=25,
        )
        response = APIClient().get('/api/orders/sync/')

        self.assertEqual(response.status_code, 200)
        row = next(item for item in response.data if item['order_id'] == order.pk)
        self.assertEqual(row['customer_id'], self.user.pk)
        self.assertEqual(row['session_id'], 'session-1')
        self.assertEqual(row['utm_campaign'], 'instagram_winter_2026')
        self.assertEqual(
            row['campaign_id'],
            '46a56cba-29ef-4f15-90df-7529ceca32c2',
        )

    @override_settings(
        MENZE_PLUGIN_ORDER_WEBHOOK_URL='https://plugin.test/order-complete/'
    )
    @patch('store.views.requests.post')
    def test_complete_order_sets_delivered_and_sends_webhook(self, post):
        post.return_value.raise_for_status.return_value = None
        order = Order.objects.create(
            user=self.user,
            status='pending',
            total_price=25,
            session_id='session-1',
            utm_campaign='instagram_winter_2026',
            campaign_id='46a56cba-29ef-4f15-90df-7529ceca32c2',
        )

        response = self.client.post(
            f'/api/orders/{order.pk}/complete/'
        )

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, 'delivered')
        self.assertTrue(response.data['plugin_webhook_sent'])
        post.assert_called_once()

    @override_settings(
        MENZE_PLUGIN_ORDER_WEBHOOK_URL='https://plugin.test/order-complete/'
    )
    @patch('store.views.requests.post')
    def test_create_order_sends_plugin_webhook_immediately(self, post):
        post.return_value.raise_for_status.return_value = None
        response = self.client.post(
            '/api/orders/',
            data={
                'items': [{'product_id': self.product.pk, 'quantity': 1}],
                'session_id': 'session-1',
                'utm_source': 'facebook',
                'utm_medium': 'paid_social',
                'utm_campaign': 'winter-sale',
                'campaign_id': '46a56cba-29ef-4f15-90df-7529ceca32c2',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data['plugin_webhook_sent'])
        post.assert_called_once()
        payload = post.call_args.kwargs['json']
        self.assertEqual(payload['user_id'], str(self.user.pk))
        self.assertEqual(payload['session_id'], 'session-1')
        self.assertEqual(payload['utm_campaign'], 'winter-sale')
        self.assertEqual(
            payload['campaign_id'],
            '46a56cba-29ef-4f15-90df-7529ceca32c2',
        )
        self.assertEqual(payload['order_items'][0]['product_id'], self.product.pk)
