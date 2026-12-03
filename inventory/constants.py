from django.db import models


class ProductType(models.TextChoices):
    RAW = 'RAW', 'Raw material'
    SEMI_FINISHED = 'SEMI_FINISHED', 'Semi-finished product'
    FINISHED = 'FINISHED', 'Finished goods'
    TRADING = 'TRADING', 'Trading goods'
    SPARE = 'SPARE', 'Spare part'
    CONSUMABLE = 'CONSUMABLE', 'Consumable'
    TOOL = 'TOOL', 'Tool or equipment'


MAX_IMAGES = 5
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_DIMENSION = 3000
