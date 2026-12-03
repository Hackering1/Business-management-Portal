"""Labels and guidance for choosing a stock transaction."""
from .operations import FOLLOW, PROD_KINDS


ACTION_GROUPS = (
    ('Everyday stock tasks', ('GRN', 'TRANSFER_SEND', 'TRANSFER_RECEIVE', 'OPENING')),
    ('Sales and returns', ('RESERVE', 'DISPATCH', 'RELEASE', 'SALES_RETURN', 'SUPPLIER_RETURN')),
    ('Stock corrections', ('ADJUST_IN', 'ADJUST_OUT', 'CONDITION', 'REVERSE', 'TRANSFER_RETURN')),
    ('Manufacturing', ('PROD_RESERVE', 'MATERIAL_ISSUE', 'CONSUME', 'OUTPUT', 'MATERIAL_RETURN', 'PROD_RELEASE', 'WASTE')),
)

ACTION_GUIDANCE = {
    'GRN': ('Receive a purchase', 'Select a line from an issued purchase order and enter what arrived.'),
    'TRANSFER_SEND': ('Send stock to another location', 'Choose where the stock is now and where it is going.'),
    'TRANSFER_RECEIVE': ('Receive a transfer', 'Select the original dispatch and record what arrived at its destination.'),
    'OPENING': ('Set opening stock', 'Record stock you already have when setting up a product at a location.'),
    'ADJUST_IN': ('Add stock after a count', 'Record the extra quantity and explain the difference.'),
    'ADJUST_OUT': ('Remove stock after a count', 'Record the missing quantity and explain the difference.'),
    'RESERVE': ('Reserve stock for an invoice', 'Set aside available stock for an issued invoice.'),
    'DISPATCH': ('Dispatch reserved stock', 'Select the reservation and record the quantity sent to the customer.'),
}

PURCHASE_KINDS = ('GRN', 'SUPPLIER_RETURN')
SALES_KINDS = ('RESERVE', 'RELEASE', 'DISPATCH', 'SALES_RETURN')
DESTINATION_KINDS = ('TRANSFER_SEND', 'MATERIAL_ISSUE', 'MATERIAL_RETURN')
COST_KINDS = ('OPENING', 'ADJUST_IN', 'GRN', 'OUTPUT')

FIELD_KINDS = {
    'po_item': PURCHASE_KINDS,
    'invoice_item': SALES_KINDS,
    'source': (*FOLLOW, 'REVERSE'),
    'production': PROD_KINDS,
    'destination': DESTINATION_KINDS,
    'destination_condition': ('CONDITION',),
    'unit_cost': COST_KINDS,
    'damaged': ('GRN',),
    'rejected': ('GRN',),
}


def stock_actions(choices):
    allowed = {kind: label for kind, label in choices if kind}
    return {
        kind: {
            'kind': kind,
            'label': ACTION_GUIDANCE.get(kind, (label, ''))[0],
            'help': ACTION_GUIDANCE.get(kind, (label, ''))[1],
        }
        for kind, label in allowed.items()
    }
