from django.urls import path
from . import views
from .bulk_import import bulk_product_import

urlpatterns = [
    path('', views.index, name='inventory_index'),
    path('settings/', views.settings, name='inventory_settings'),
    path('products/', views.product_list, name='inventory_product_list'),
    path('products/import/', bulk_product_import, name='inventory_product_import'),
    path('products/<int:pk>/', views.product_detail, name='inventory_product_detail'),
    path('products/<int:pk>/images/add/', views.image_add, name='inventory_product_image_add'),
    path('images/<int:pk>/', views.image_view, name='inventory_product_image_view'),
    path('images/<int:pk>/remove/', views.image_remove, name='inventory_product_image_remove'),
]
for kind, slug in [('product', 'products'), ('category', 'categories'), ('unit', 'units')]:
    if kind != 'product':
        urlpatterns.append(path(f'{slug}/', views.master_list, {'kind': kind}, name=f'inventory_{kind}_list'))
    urlpatterns += [
        path(f'{slug}/create/', views.edit_record, {'kind': kind}, name=f'inventory_{kind}_create'),
        path(f'{slug}/<int:pk>/edit/', views.edit_record, {'kind': kind}, name=f'inventory_{kind}_edit'),
        path(f'{slug}/<int:pk>/deactivate/', views.change_status, {'kind': kind, 'active': False}, name=f'inventory_{kind}_deactivate'),
        path(f'{slug}/<int:pk>/reactivate/', views.change_status, {'kind': kind, 'active': True}, name=f'inventory_{kind}_reactivate'),
    ]

from . import operation_views as op
urlpatterns += [
    path('dashboard/',op.dashboard,name='inventory_operation_dashboard'),
    path('tools/',op.tools,name='inventory_tools'),
    path('masters/<str:kind>/',op.master,name='inventory_operation_master'),
    path('masters/<str:kind>/add/',op.master_add,name='inventory_operation_master_add'),
    path('warehouse-access/<int:pk>/revoke/',op.revoke_access,name='inventory_warehouse_revoke'),
    path('stock/',op.stock,name='inventory_stock'),
    path('ledger/',op.ledger,name='inventory_ledger'),
    path('transactions/',op.documents,name='inventory_stock_documents'),
    path('transactions/new/',op.choose_action,name='inventory_stock_choose_action'),
    path('transactions/add/',op.document_add,name='inventory_stock_document_add'),
    path('transactions/<int:pk>/',op.document,name='inventory_stock_document'),
    path('transactions/<int:pk>/pdf/',op.document_pdf,name='inventory_stock_document_pdf'),
    path('transactions/<int:pk>/<str:action>/',op.document_action,name='inventory_stock_document_action'),
    path('barcodes/',op.barcode_lookup,name='inventory_barcodes'),
    path('barcodes/<str:kind>/<int:pk>/',op.barcode_label,name='inventory_barcode_label'),
    path('manufacturing/',op.manufacturing,name='inventory_manufacturing'),
    path('manufacturing/bom/add/',op.bom_add,name='inventory_bom_add'),
    path('manufacturing/bom/<int:pk>/approve/',op.bom_approve,name='inventory_bom_approve'),
    path('manufacturing/production/add/',op.production_add,name='inventory_production_add'),
    path('manufacturing/production/<int:pk>/<str:action>/',op.production_action,name='inventory_production_action'),
    path('reports/',op.report,name='inventory_reports'),
]

for kind in ("warehouses","locations","access","batches","conversions"):
    urlpatterns.append(path(f"manage/{kind}/",op.master,{"kind":kind},name=f"inventory_master_{kind}"))

urlpatterns.append(path("scan/",op.scan_line,name="inventory_scan_line"))

urlpatterns += [path("masters/<str:kind>/<int:pk>/edit/",op.master_add,name="inventory_operation_master_edit"),path("masters/<str:kind>/<int:pk>/status/",op.master_status,name="inventory_operation_master_status")]
