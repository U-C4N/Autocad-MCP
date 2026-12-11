"""Sheet nesting (1.8.1): a drawing's parts laid out on stock sheets with the least scrap.

``parts``     which entities are parts and what travels with each
``geometry``  polygon helpers (area, distance, congruence)
``raster``    footprints on a grid, with the spacing guarantee
``packer``    the search over orders and placement rules
``run``       ``nest_parts``: read, search, write, measure back
"""

from engineering.nesting.run import nest_parts

__all__ = ["nest_parts"]
