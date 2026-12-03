from concurrent.futures import ThreadPoolExecutor
from unittest import skipUnless
from django.db import close_old_connections, connection, connections
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from companies.models import Membership
from core.testing import make_company, make_user, join, login
from inventory.models import InventorySettings, Product, ProductCategory, UnitOfMeasure


@skipUnless(connection.vendor == 'postgresql', 'PostgreSQL row locks required')
@override_settings(DEBUG=True, STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class CatalogueConcurrencyTests(TransactionTestCase):
    def test_parallel_duplicate_sku_only_one_created(self):
        company = make_company('Concurrent inventory')
        InventorySettings.objects.create(company=company, is_enabled=True)
        user = make_user('inv-concurrent')
        membership = join(user, company, Membership.Role.ADMIN)
        category = ProductCategory.objects.create(company=company, name='Category', code='CAT')
        unit = UnitOfMeasure.objects.create(company=company, name='Unit', code='NOS')
        def worker(n):
            close_old_connections()
            try:
                c = login(user, membership)
                return c.post(reverse('inventory_product_create'), {'name': f'Product {n}', 'sku': 'SAME', 'product_type': 'TRADING', 'category': category.pk, 'base_unit': unit.pk, 'gst_rate': '0'}).status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        self.assertCountEqual(results, [302, 200])
        self.assertEqual(Product.objects.filter(company=company, sku='SAME').count(), 1)

    def test_parallel_last_stock_issue(self):
        from decimal import Decimal
        from django.test import RequestFactory
        from django.core.exceptions import ValidationError
        from inventory.models import Warehouse, WarehouseLocation, StockBalance, StockDocument, StockLine, StockMovement
        from inventory.operations import transition_document
        company = make_company('Concurrent stock')
        InventorySettings.objects.create(company=company,is_enabled=True)
        user=make_user('inv-stock-concurrent');membership=join(user,company,Membership.Role.ADMIN)
        category=ProductCategory.objects.create(company=company,name='Category',code='CAT')
        unit=UnitOfMeasure.objects.create(company=company,name='Each',code='NOS')
        product=Product.objects.create(company=company,category=category,base_unit=unit,sku='LAST',name='Last stock',product_type='TRADING')
        wh=Warehouse.objects.create(company=company,name='Main',code='MAIN')
        loc=WarehouseLocation.objects.create(company=company,warehouse=wh,code='A')
        def request():
            r=RequestFactory().post('/');r.active_company=company;r.active_membership=membership;r.user=user;return r
        def draft(ref,kind,quantity,cost=0):
            d=StockDocument.objects.create(company=company,reference=ref,kind=kind,reason='Concurrent test',created_by=user)
            StockLine.objects.create(company=company,document=d,product=product,location=loc,quantity=quantity,unit_cost=cost)
            transition_document(request(),d.pk,'approve');return d
        opening=draft('OPEN','OPENING',10,2);transition_document(request(),opening.pk,'post')
        first=draft('OUT-1','ADJUST_OUT',8);second=draft('OUT-2','ADJUST_OUT',8)
        def worker(pk):
            close_old_connections()
            try:
                try:transition_document(request(),pk,'post');return 'posted'
                except ValidationError:return 'blocked'
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(worker,[first.pk,second.pk]))
        self.assertCountEqual(results,['posted','blocked'])
        self.assertEqual(StockBalance.objects.get(product=product,location=loc).quantity,Decimal('2'))
        self.assertEqual(StockMovement.objects.filter(company=company).count(),2)
