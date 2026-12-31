import django.db.models.functions.math
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("orders", "0004_reconcile_orders")]
    operations = [
        migrations.AddConstraint(
            model_name='coupon',
            constraint=models.CheckConstraint(condition=models.Q(('used_count__lte', models.F('usage_limit'))), name='coupon_usage_within_limit'),
        ),
        migrations.AddConstraint(
            model_name='order',
            constraint=models.CheckConstraint(condition=models.Q(('discount_amount__lte', models.F('subtotal_amount')), ('total_amount', django.db.models.functions.math.Round(django.db.models.expressions.CombinedExpression(django.db.models.expressions.CombinedExpression(models.F('subtotal_amount'), '-', models.F('discount_amount')), '+', models.F('delivery_fee')), 2))), name='order_total_matches_components'),
        ),
        migrations.AddConstraint(
            model_name='orderitem',
            constraint=models.CheckConstraint(condition=models.Q(('sub_total', django.db.models.functions.math.Round(django.db.models.expressions.CombinedExpression(models.F('unit_price'), '*', models.F('quantity')), 2))), name='order_item_total_matches_quantity'),
        ),
        migrations.AddConstraint(
            model_name='payment',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('paid_at__isnull', False), ('status__in', ['SIMULATED', 'REFUNDED'])), models.Q(('paid_at__isnull', True), ('status__in', ['PENDING', 'CANCELLED'])), _connector='OR'), name='payment_status_matches_time'),
        ),
    ]
