"""PostgreSQL acceptance cases; execute only in a disposable isolated test DB."""
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from django.urls import reverse
from inventory.models import Warehouse, WarehouseLocation, StockDocument, StockLine, StockBalance, StockMovement
from inventory.operations import transition_document
from .helpers import CatalogueCase

class OperationsTests(CatalogueCase):
    def setUp(self):
        super().setUp()
        self.wh=Warehouse.objects.create(company=self.company,code='MAIN',name='Main')
        self.loc=WarehouseLocation.objects.create(company=self.company,warehouse=self.wh,code='A')
        self.other_wh=Warehouse.objects.create(company=self.company,code='SECOND',name='Second')
        self.dest=WarehouseLocation.objects.create(company=self.company,warehouse=self.other_wh,code='B')
        self.request=RequestFactory().post('/')
        self.request.user=self.admin;self.request.active_company=self.company;self.request.active_membership=self.admin_membership
    def draft(self,ref,kind,q,location=None,**kw):
        d=StockDocument.objects.create(company=self.company,reference=ref,kind=kind,created_by=self.admin,reason='Test')
        l=StockLine.objects.create(company=self.company,document=d,product=self.product,location=location or self.loc,quantity=Decimal(q),**kw)
        transition_document(self.request,d.pk,'approve')
        return d,l
    def post(self,ref,kind,q,**kwargs):
        d,l=self.draft(ref,kind,q,**kwargs);transition_document(self.request,d.pk,'post');l.refresh_from_db();return d,l
    def test_negative_stock_rolls_back(self):
        self.post('OPEN','OPENING','10',unit_cost=Decimal('2'))
        d,l=self.draft('OUT','ADJUST_OUT','11')
        with self.assertRaises(ValidationError):transition_document(self.request,d.pk,'post')
        self.assertEqual(StockBalance.objects.get(location=self.loc).quantity,10)
        self.assertEqual(StockMovement.objects.filter(company=self.company).count(),1)
        d.refresh_from_db();self.assertEqual(d.status,'APPROVED')
    def test_duplicate_post_is_idempotent(self):
        d,l=self.post('OPEN','OPENING','10',unit_cost=Decimal('2'))
        transition_document(self.request,d.pk,'post')
        self.assertEqual(StockBalance.objects.get(location=self.loc).quantity,10)
        self.assertEqual(StockMovement.objects.filter(company=self.company).count(),1)
    def test_transfer_partial_and_overreceipt(self):
        self.post('OPEN','OPENING','10',unit_cost=Decimal('2'))
        d,s=self.post('SEND','TRANSFER_SEND','6',destination=self.dest)
        self.post('RECEIVE','TRANSFER_RECEIVE','4',location=self.dest,source=s)
        self.assertEqual(StockBalance.objects.get(location=self.loc).quantity,4)
        self.assertEqual(StockBalance.objects.get(location=self.dest).quantity,4)
        d,l=self.draft('OVER','TRANSFER_RECEIVE','3',location=self.dest,source=s)
        with self.assertRaises(ValidationError):transition_document(self.request,d.pk,'post')
        self.assertEqual(StockBalance.objects.get(location=self.dest).quantity,4)

    def test_completed_transfer_history_does_not_block_product_deactivation(self):
        self.post('OPEN', 'OPENING', '10')
        _, sent = self.post('SEND', 'TRANSFER_SEND', '10', destination=self.dest)
        deactivate = reverse('inventory_product_deactivate', args=[self.product.pk])
        self.assertContains(self.client.post(deactivate, follow=True), 'remaining in-transit stock')
        self.post('RECEIVE', 'TRANSFER_RECEIVE', '6', location=self.dest, source=sent)
        self.post('RETURN', 'TRANSFER_RETURN', '4', source=sent)
        self.post('OUT-DEST', 'ADJUST_OUT', '6', location=self.dest)
        self.post('OUT-SOURCE', 'ADJUST_OUT', '4')
        self.client.post(deactivate)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)

    def test_alternative_entry_unit_preview_and_posted_quantity_agree(self):
        from inventory.models import ProductUnit, UnitOfMeasure

        box = UnitOfMeasure.objects.create(company=self.company, name='Box', code='BOX')
        ProductUnit.objects.create(company=self.company, product=self.product, unit=box, factor=10)
        add_transaction = reverse('inventory_stock_document_add')
        response = self.client.get(add_transaction)
        self.assertContains(response, 'all quantities on the line use that unit')
        self.assertContains(response, 'data-base-unit="NOS"')
        response = self.client.post(add_transaction, {
            'kind': 'OPENING', 'reference': 'BOXES',
            'lines-TOTAL_FORMS': '1', 'lines-INITIAL_FORMS': '0',
            'lines-0-product': self.product.pk, 'lines-0-location': self.loc.pk,
            'lines-0-entry_unit': box.pk, 'lines-0-quantity': '2', 'lines-0-unit_cost': '25',
            'lines-0-condition': 'USABLE', 'lines-0-destination_condition': 'USABLE',
        })
        if response.status_code != 302:
            errors = response.context['form'].errors, response.context['formset'].errors
            messages = [str(message) for message in response.context['messages']]
            self.fail(f'Stock draft was rejected: {errors}, {messages}')
        doc = StockDocument.objects.get(company=self.company, reference='BOXES')
        for action in ('approve', 'post'):
            self.client.post(reverse('inventory_stock_document_action', args=[doc.pk, action]))
        balance = StockBalance.objects.get(company=self.company, product=self.product, location=self.loc)
        self.assertEqual((balance.quantity, balance.value), (20, 500))

    def test_action_chooser_respects_role_and_carries_company_product(self):
        from core.testing import login

        chooser = reverse('inventory_stock_choose_action')
        response = self.client.get(chooser, {'product': self.product.pk})
        self.assertContains(response, 'Receive a purchase')
        self.assertContains(response, f'?kind=OPENING&amp;product={self.product.pk}')
        foreign = self.client.get(chooser, {'product': self.other_product.pk})
        self.assertIsNone(foreign.context['product'])
        staff = login(self.staff, self.staff_membership)
        self.assertNotContains(staff.get(chooser), 'Set opening stock')
        self.assertNotContains(staff.get(reverse('inventory_tools')), 'Warehouse access')

    def test_guided_receipt_starts_with_one_line_and_the_only_location(self):
        self.dest.is_active = False
        self.dest.save(update_fields=['is_active'])
        response = self.client.get(reverse('inventory_stock_document_add'),
                                   {'kind': 'GRN', 'product': self.product.pk})
        self.assertContains(response, '<h1>Receive a purchase</h1>', html=True)
        self.assertTrue(response.context['focuses_action'])
        formset = response.context['formset']
        self.assertEqual(formset.total_form_count(), 1)
        self.assertEqual(formset.forms[0]['location'].value(), self.loc.pk)
        self.assertEqual(formset.forms[0]['product'].value(), self.product.pk)

    def test_stock_filter_keeps_access_and_selects_one_product(self):
        self.post('OPEN', 'OPENING', '5')
        url = reverse('inventory_stock')
        response = self.client.get(url, {'product': self.product.pk, 'warehouse': self.wh.pk})
        self.assertEqual(response.context['page_obj'].paginator.count, 1)
        self.assertEqual(self.client.get(url, {'product': self.other_product.pk}).status_code, 404)
        response = self.client.get(url, {'product': self.product.pk, 'warehouse': self.other_wh.pk})
        self.assertEqual(response.context['page_obj'].paginator.count, 0)

    def test_staff_can_view_other_warehouse_stock_without_transaction_access(self):
        from core.testing import login
        from inventory.models import WarehouseAccess

        self.post('MAIN-OPEN', 'OPENING', '8')
        remote, _ = self.post('SECOND-OPEN', 'OPENING', '2', location=self.dest)
        third_party = Warehouse.objects.create(company=self.other, code='PRIVATE', name='Other company')
        WarehouseAccess.objects.create(company=self.company, warehouse=self.wh, membership=self.staff_membership)
        staff = login(self.staff, self.staff_membership)

        stock_page = staff.get(reverse('inventory_stock'), {'warehouse': self.other_wh.pk})
        self.assertContains(stock_page, 'SECOND/B')
        self.assertNotContains(stock_page, 'Stock value')
        self.assertNotContains(stock_page, third_party.name)
        second_detail = reverse('inventory_stock_document', args=[remote.pk])
        self.assertContains(self.client.get(second_detail), 'SECOND-OPEN')
        self.assertEqual(staff.get(second_detail).status_code, 404)
        activity = staff.get(reverse('inventory_stock_documents'))
        self.assertContains(activity, 'MAIN-OPEN')
        self.assertNotContains(activity, 'SECOND-OPEN')

        create = reverse('inventory_stock_document_add')
        response = staff.get(create, {'kind': 'ADJUST_IN'})
        formset = response.context['formset']
        location_options = formset.forms[0].fields['location'].queryset
        self.assertTrue(location_options.filter(pk=self.loc.pk).exists())
        self.assertFalse(location_options.filter(pk=self.dest.pk).exists())

    def test_acknowledged_purchase_order_can_cancel_unless_it_has_stock_activity(self):
        from django.utils import timezone
        from purchase_orders.models import PurchaseOrder, PurchaseOrderItem
        from vendors.models import Vendor

        vendor = Vendor.objects.create(company=self.company, name='Supplier')
        for ref, has_receipt in (('PO-CLEAR', False), ('PO-HAS-RECEIPT', True)):
            po = PurchaseOrder.objects.create(company=self.company, vendor=vendor, document_number=ref,
                                              document_date=timezone.localdate(), status='ACKNOWLEDGED', created_by=self.admin)
            if has_receipt:
                item = PurchaseOrderItem.objects.create(purchase_order=po, product=self.product, description='Part',
                                                        quantity=1, unit=self.unit.code, unit_price=10)
                self.post('RECEIPT', 'GRN', '1', po_item=item)
            self.assertContains(self.client.get(reverse('purchase_order_detail', args=[po.pk])), 'Cancel purchase order')
            self.client.post(reverse('purchase_order_set_status', args=[po.pk, 'CANCELLED']))
            po.refresh_from_db()
            self.assertEqual(po.status, 'ACKNOWLEDGED' if has_receipt else 'CANCELLED')

    def test_approved_production_cancels_when_transactions_are_reconciled(self):
        from inventory.models import BillOfMaterial, BillOfMaterialItem, InventorySettings, Product, ProductionOrder

        InventorySettings.objects.filter(company=self.company).update(manufacturing_enabled=True)
        finished = Product.objects.create(company=self.company, category=self.cat, base_unit=self.unit,
                                          sku='FINISHED', name='Finished', product_type='FINISHED')
        bom = BillOfMaterial.objects.create(company=self.company, product=finished, version='QA', output_quantity=1, is_approved=True)
        BillOfMaterialItem.objects.create(company=self.company, bom=bom, product=self.product, quantity=1)
        wip = WarehouseLocation.objects.create(company=self.company, warehouse=self.wh, code='WIP', kind='WIP')
        order = ProductionOrder.objects.create(company=self.company, bom=bom, reference='QA-ORDER',
                                               quantity=1, storage=self.loc, wip=wip, status='APPROVED')
        self.post('OPEN', 'OPENING', '1')
        _, reserve = self.post('RESERVE', 'PROD_RESERVE', '1', production=order)
        cancel = reverse('inventory_production_action', args=[order.pk, 'cancel'])
        self.assertContains(self.client.get(reverse('inventory_manufacturing')), 'Cancel order')
        self.assertContains(self.client.post(cancel, follow=True), 'Release the remaining material reservations')
        order.refresh_from_db()
        self.assertEqual(order.status, 'APPROVED')
        self.post('RELEASE', 'PROD_RELEASE', '1', production=order, source=reserve)
        self.client.post(cancel)
        order.refresh_from_db()
        self.assertEqual(order.status, 'CANCELLED')
        self.client.post(reverse('inventory_settings'), {'is_enabled': 'on'})
        self.assertFalse(InventorySettings.objects.get(company=self.company).manufacturing_enabled)

    def test_purchase_receipts_show_newest_page_and_export_all_scoped_lines(self):
        from datetime import timedelta
        from django.utils import timezone
        from purchase_orders.models import PurchaseOrder, PurchaseOrderItem
        from vendors.models import Vendor

        today = timezone.localdate()
        vendor = Vendor.objects.create(company=self.company, name='Supplier')
        older = PurchaseOrder.objects.create(company=self.company, vendor=vendor, document_number='PO-OLDER',
                                            document_date=today - timedelta(days=1), status='ISSUED', created_by=self.admin)
        newer = PurchaseOrder.objects.create(company=self.company, vendor=vendor, document_number='PO-NEWEST',
                                            document_date=today, status='ISSUED', created_by=self.admin)
        PurchaseOrderItem.objects.bulk_create([
            PurchaseOrderItem(purchase_order=older, product=self.product, description='Part', quantity=1, unit=self.unit.code)
            for _ in range(101)
        ])
        row = PurchaseOrderItem.objects.create(purchase_order=newer, product=self.product, description='Part',
                                              quantity=3, unit=self.unit.code, unit_price=10)
        self.post('RECEIPT', 'GRN', '2', po_item=row)
        url = reverse('inventory_reports')
        first = self.client.get(url, {'report': 'purchases'})
        self.assertEqual(first.context['rows'][0][0], 'PO-NEWEST')
        self.assertEqual(first.context['rows'][0][3], 2)
        last = self.client.get(url, {'report': 'purchases', 'page': '5'})
        self.assertEqual(len(last.context['rows']), 2)
        download = self.client.get(url, {'report': 'purchases', 'format': 'csv'})
        lines = b''.join(download.streaming_content).splitlines()
        self.assertEqual(len(lines), 103)
        self.assertTrue(lines[1].startswith(b'PO-NEWEST,'))

    def test_weighted_average_and_issue(self):
        self.post('OPEN','OPENING','10',unit_cost=Decimal('2'))
        self.post('IN','ADJUST_IN','10',unit_cost=Decimal('4'))
        self.post('OUT','ADJUST_OUT','5')
        b=StockBalance.objects.get(location=self.loc);self.assertEqual(b.quantity,15);self.assertEqual(b.value,45)
    def test_module_dashboard_and_stock_views(self):
        for name in ('inventory_operation_dashboard','inventory_stock','inventory_ledger','inventory_stock_documents','inventory_reports','inventory_stock_document_add'):
            self.assertEqual(self.client.get(reverse(name)).status_code,200,name)
    def test_scanner_rejects_foreign_company(self):
        response=self.client.get(reverse('inventory_scan_line'),{'code':f'INV:{self.other.pk}:{self.other_product.pk}'})
        self.assertEqual(response.status_code,404)
    def test_grn_and_invoice_reservation_dispatch(self):
        from datetime import date
        from clients.models import Client
        from vendors.models import Vendor
        from purchase_orders.models import PurchaseOrder, PurchaseOrderItem
        from invoices.models import Invoice, InvoiceItem
        vendor=Vendor.objects.create(company=self.company,name='Supplier')
        customer=Client.objects.create(company=self.company,name='Customer')
        po=PurchaseOrder.objects.create(company=self.company,vendor=vendor,document_number='PO-TEST',document_date=date(2026,1,1),status='ISSUED',created_by=self.admin)
        item=PurchaseOrderItem.objects.create(purchase_order=po,product=self.product,description='Item',unit=self.unit.code,quantity=10,unit_price=20,product_sku=self.product.sku)
        self.post('GRN1','GRN','4',po_item=item)
        self.post('GRN2','GRN','6',po_item=item)
        self.assertEqual(StockBalance.objects.get(location=self.loc).quantity,10)
        d,l=self.draft('GRN3','GRN','1',po_item=item)
        with self.assertRaises(ValidationError):transition_document(self.request,d.pk,'post')
        inv=Invoice.objects.create(company=self.company,client=customer,document_number='INV-TEST2',document_date=date(2026,1,1),status='ISSUED',created_by=self.admin)
        invitem=InvoiceItem.objects.create(invoice=inv,product=self.product,description='Item',unit=self.unit.code,quantity=6,unit_price=30,product_sku=self.product.sku)
        d,res=self.post('RES','RESERVE','6',invoice_item=invitem)
        b=StockBalance.objects.get(location=self.loc);self.assertEqual((b.quantity,b.reserved),(10,6))
        d,dispatch=self.post('SEND','DISPATCH','4',invoice_item=invitem,source=res)
        b.refresh_from_db();self.assertEqual((b.quantity,b.reserved),(6,2))
        self.post('RELEASE','RELEASE','2',invoice_item=invitem,source=res)
        self.post('RETURN','SALES_RETURN','2',invoice_item=invitem,source=dispatch)
        b.refresh_from_db();self.assertEqual((b.quantity,b.reserved),(8,0))
    def test_cross_company_location_denied(self):
        other_wh=Warehouse.objects.create(company=self.other,code='X',name='Other')
        other_loc=WarehouseLocation.objects.create(company=self.other,warehouse=other_wh,code='X')
        from django.db import IntegrityError, transaction, connection
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StockBalance.objects.create(company=self.company,product=self.product,location=other_loc)
                with connection.cursor() as cursor:cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
    def test_manufacturing_partial_output(self):
        from inventory.models import InventorySettings, BillOfMaterial, BillOfMaterialItem, ProductionOrder, Product
        InventorySettings.objects.filter(company=self.company).update(manufacturing_enabled=True)
        finished=Product.objects.create(company=self.company,category=self.cat,base_unit=self.unit,sku='FG',name='Finished',product_type='FINISHED')
        bom=BillOfMaterial.objects.create(company=self.company,product=finished,version='V1',output_quantity=1,is_approved=True)
        BillOfMaterialItem.objects.create(company=self.company,bom=bom,product=self.product,quantity=2)
        wip=WarehouseLocation.objects.create(company=self.company,warehouse=self.wh,code='WIP',kind='WIP')
        order=ProductionOrder.objects.create(company=self.company,bom=bom,reference='PROD',quantity=2,storage=self.loc,wip=wip,status='APPROVED')
        self.post('RAW','OPENING','4',unit_cost=Decimal('2'))
        d,res=self.post('PRE','PROD_RESERVE','4',production=order)
        self.post('ISSUE','MATERIAL_ISSUE','4',production=order,source=res,destination=wip)
        self.post('USE','CONSUME','2',location=wip,production=order)
        d=StockDocument.objects.create(company=self.company,reference='OUTPUT',kind='OUTPUT',created_by=self.admin,reason='Approved provisional cost')
        StockLine.objects.create(company=self.company,document=d,product=finished,location=self.loc,quantity=1,unit_cost=4,production=order)
        transition_document(self.request,d.pk,'approve');transition_document(self.request,d.pk,'post')
        self.assertEqual(StockBalance.objects.get(product=finished,location=self.loc).quantity,1)
        self.assertEqual(StockBalance.objects.get(product=self.product,location=wip).quantity,2)

    def test_billing_branch_warehouse_receipts_and_sales_remain_separate(self):
        from django.utils import timezone
        from companies.models import CompanyBranch
        from clients.models import Client
        from vendors.models import Vendor
        from invoices.models import Invoice, InvoiceItem
        from purchase_orders.models import PurchaseOrder, PurchaseOrderItem

        customer = Client.objects.create(company=self.company, name="Branch customer")
        vendor = Vendor.objects.create(company=self.company, name="Branch supplier")
        branches = [
            CompanyBranch.objects.create(company=self.company, name="AP", code="AP", state_code="37",
                address="AP address", billing_status="UNREGISTERED", warehouse=self.wh),
            CompanyBranch.objects.create(company=self.company, name="KA", code="KA", state_code="29",
                address="KA address", billing_status="UNREGISTERED", warehouse=self.other_wh),
        ]
        for idx, (branch, loc, wrong_loc) in enumerate(zip(branches, (self.loc, self.dest), (self.dest, self.loc))):
            po = PurchaseOrder.objects.create(company=self.company, vendor=vendor, branch=branch,
                document_number=f"BR-PO-{idx}", document_date=timezone.localdate(), status="ISSUED", created_by=self.admin)
            po_item = PurchaseOrderItem.objects.create(purchase_order=po, product=self.product,
                description="Part", quantity=5, unit=self.unit.code, unit_price=10)
            invoice = Invoice.objects.create(company=self.company, client=customer, branch=branch,
                document_number=f"BR-INV-{idx}", document_date=timezone.localdate(), status="ISSUED", created_by=self.admin)
            inv_item = InvoiceItem.objects.create(invoice=invoice, product=self.product,
                description="Part", quantity=2, unit=self.unit.code, unit_price=20)
            for kind, item in (("GRN", {"po_item": po_item}), ("RESERVE", {"invoice_item": inv_item})):
                d, _ = self.draft(f"WRONG-{kind}-{idx}", kind, "1", location=wrong_loc, **item)
                with self.assertRaisesMessage(ValidationError, "warehouse linked"):
                    transition_document(self.request, d.pk, "post")
                d.refresh_from_db()
                self.assertEqual(d.status, "APPROVED")
            self.post(f"RECEIVE-{idx}", "GRN", "5", location=loc, po_item=po_item)
            _, reserve = self.post(f"RESERVE-{idx}", "RESERVE", "2", location=loc, invoice_item=inv_item)
            self.post(f"DISPATCH-{idx}", "DISPATCH", "2", location=loc, invoice_item=inv_item, source=reserve)
            self.assertEqual(StockBalance.objects.get(location=loc).quantity, Decimal("3"))
        self.assertEqual(StockBalance.objects.get(location=self.loc).quantity, Decimal("3"))
        self.assertEqual(StockBalance.objects.get(location=self.dest).quantity, Decimal("3"))

    def test_stock_transaction_form_queries_are_bounded_with_large_history(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        # Realistic handover history: many posted lines, including two
        # warehouses, all available to the admin in the source selector.
        def add_history(reference, start, end):
            history = StockDocument.objects.create(
                company=self.company, reference=reference, kind="ADJUST_IN",
                created_by=self.admin, reason="Regression test",
            )
            StockLine.objects.bulk_create([
                StockLine(company=self.company, document=history,
                    product=self.product, location=self.loc if index % 2 else self.dest,
                    quantity=Decimal(index + 1))
                for index in range(start, end)
            ])
            transition_document(self.request, history.pk, "approve")
            transition_document(self.request, history.pk, "post")

        add_history("HISTORY-SMALL", 0, 1)
        url = reverse("inventory_stock_document_add")
        with CaptureQueriesContext(connection) as baseline:
            small = self.client.get(url, {"kind": "OPENING"})
        self.assertEqual(small.status_code, 200)
        add_history("HISTORY-LARGE", 1, 360)
        with CaptureQueriesContext(connection) as expanded:
            large = self.client.get(url, {"kind": "OPENING"})
        self.assertEqual(large.status_code, 200)
        self.assertContains(large, "HISTORY-LARGE")
        self.assertContains(large, "360.000")
        self.assertLessEqual(len(expanded), len(baseline) + 6,
            f"Stock history grew from 1 to 360 lines, queries grew from {len(baseline)} to {len(expanded)}")
