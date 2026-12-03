from django.conf import settings

from .models import Membership


WORKSPACE_NAVIGATION = (
    ("Workspace", (
        ("Dashboard", "dashboard", "grid-1x2", ("dashboard",), ()),
        ("Documents", "document_center", "folder2-open", ("document_center",), ()),
    )),
    ("Sales", (
        ("Clients", "client_list", "people", ("client_",), ()),
        ("Enquiries", "enquiry_list", "inbox", ("enquiry_",), ()),
        ("Quotations", "quotation_list", "file-earmark-text", ("quotation_",), ()),
    )),
    ("Purchasing", (
        ("Vendors", "vendor_list", "truck", ("vendor_",), ()),
        ("Purchase orders", "purchase_order_list", "bag-check", ("purchase_order_",), ()),
    )),
    ("Finance", (
        ("Invoices", "invoice_list", "receipt", ("invoice_",), ()),
        ("Payments", "payment_list", "wallet2", ("payment_",), ()),
        ("Reports", "report_dashboard", "bar-chart-line", ("report_", "invoice_report_csv"), ()),
    )),
    ("Administration", (
        ("Company settings", "company_settings", "gear", ("company_settings",), (Membership.Role.ADMIN, Membership.Role.MANAGER)),
        ("Team", "company_team", "person-gear", ("company_team",), (Membership.Role.ADMIN,)),
        ("Audit history", "company_audit_log", "clock-history", ("company_audit_log",), (Membership.Role.ADMIN, Membership.Role.MANAGER)),
    )),
)


def company_context(request):
    company = getattr(request, "active_company", None)
    membership = getattr(request, "active_membership", None)
    user = getattr(request, "user", None)
    branding_dir = settings.BASE_DIR / "static" / "branding"
    context = {
        "active_company": company,
        "active_membership": membership,
        "has_brand_mark": (branding_dir / "technext-mark.png").is_file(),
        "has_brand_wordmark": (branding_dir / "technext-wordmark.png").is_file(),
    }
    if not user or not user.is_authenticated:
        return context

    match = getattr(request, "resolver_match", None)
    route = match.url_name if match else ""
    route = route or ""
    nav_route = route
    if match and route.startswith("document_") and match.kwargs.get("app_name"):
        nav_route = f"{match.kwargs['app_name']}_list"
    if route == "invoice_report_csv":
        nav_route = "report_dashboard"

    if user.is_platform_admin:
        sections = [
            ("Platform", (
                ("Overview", "platform_overview", "grid-1x2", (), ()),
                ("Companies", "company_admin_list", "buildings", ("company_admin_", "company_create"), ()),
                ("Company workspace", "platform_workspace_access", "box-arrow-in-right", (), ()),
            )),
        ]
        if user.is_superuser and user.is_staff:
            sections.append(("System", (("System administration", "admin:index", "shield-lock", (), ()),)))
        mode = "platform"
        title = "Platform administration"
        identity_role = "Platform administrator"
        role = None
    elif company and membership:
        from inventory.permissions import enabled
        from inventory.operations import active_manufacturing
        inventory_links = (
            ("Inventory dashboard", "inventory_operation_dashboard", "speedometer2", ("inventory_operation_dashboard", "inventory_index"), ()),
            ("Products", "inventory_product_list", "box-seam", ("inventory_product_", "inventory_index"), ()),
            ("Categories", "inventory_category_list", "tags", ("inventory_category_",), ()),
            ("Units of measure", "inventory_unit_list", "rulers", ("inventory_unit_",), ()),
        )
        inventory_links += (
            ("Warehouses", "inventory_master_warehouses", "building", ("inventory_master_warehouses",), ()),
            ("Warehouse locations", "inventory_master_locations", "geo-alt", ("inventory_master_locations",), ()),
            ("Warehouse access", "inventory_master_access", "person-lock", ("inventory_master_access",), (Membership.Role.ADMIN,)),
            ("Unit conversions", "inventory_master_conversions", "rulers", ("inventory_master_conversions",), ()),
            ("Batches & expiry", "inventory_master_batches", "calendar-check", ("inventory_master_batches",), ()),
            ("Stock overview", "inventory_stock", "boxes", ("inventory_stock",), ()),
            ("Stock ledger", "inventory_ledger", "journal-text", ("inventory_ledger",), ()),
            ("Stock transactions", "inventory_stock_documents", "arrow-left-right", ("inventory_stock_document",), ()),
            ("Barcode & QR", "inventory_barcodes", "upc-scan", ("inventory_barcode",), ()),
            ("Inventory reports", "inventory_reports", "bar-chart-line", ("inventory_reports",), (Membership.Role.ADMIN, Membership.Role.MANAGER)),
        )
        if active_manufacturing(company):
            inventory_links += (("Manufacturing", "inventory_manufacturing", "gear-wide-connected", ("inventory_manufacturing", "inventory_bom_", "inventory_production_"), (Membership.Role.ADMIN, Membership.Role.MANAGER)),)
        sections = []
        inventory_enabled = enabled(company)
        context["inventory_enabled"] = inventory_enabled
        for label, items in WORKSPACE_NAVIGATION:
            if label == "Finance" and inventory_enabled:
                sections.append(("Inventory", inventory_links))
            if label == "Administration":
                items += (("Inventory settings", "inventory_settings", "gear", ("inventory_settings",), (Membership.Role.ADMIN,)),)
            sections.append((label, items))
        mode = "workspace"
        title = company.name
        identity_role = membership.get_role_display()
        role = membership.role
    else:
        sections = [("Workspace access", (("Select workspace", "company_select", "buildings", ("company_select",), ()),))]
        mode = "selection"
        title = "Workspace access"
        identity_role = "Signed in"
        role = None

    groups = []
    for label, items in sections:
        links = [
            {
                "label": item_label,
                "route": name,
                "icon": icon,
                "current": "page" if route == name else "location" if nav_route.startswith(prefixes) else "",
            }
            for item_label, name, icon, prefixes, roles in items if not roles or role in roles
        ]
        if links:
            groups.append({"label": label, "links": links})
    context["portal_shell"] = {
        "mode": mode,
        "title": title,
        "identity_role": identity_role,
        "groups": groups,
        "show_switcher": mode == "workspace" and route != "company_select",
    }
    return context
