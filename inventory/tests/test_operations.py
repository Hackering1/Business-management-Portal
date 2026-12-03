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
