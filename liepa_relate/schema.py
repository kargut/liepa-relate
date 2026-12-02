"""The graph schema as data.

Every label, relationship type and property name of the graph, the statements
that create its constraints and indexes, and the lists that separate the
confidential side from the public side. The loader and the MCP tools take the
names from here and never spell one by hand.

The schema is described in docs/graph-schema.md. Keep the two in step.

This module imports nothing and reads no file.
"""


class Label:
    SUPPLIER = "Supplier"
    PRICE_LIST = "PriceList"
    OFFER = "Offer"
    PRODUCT = "Product"
    CATEGORY = "Category"
    JOB = "Job"
    ASSUMPTION = "Assumption"


class Rel:
    PUBLISHES = "PUBLISHES"
    REPLACES = "REPLACES"
    CONTAINS = "CONTAINS"
    SUPERSEDES = "SUPERSEDES"
    IS_FOR = "IS_FOR"
    IN = "IN"
    PART_OF = "PART_OF"
    ALTERNATIVE_TO = "ALTERNATIVE_TO"
    USED_WITH = "USED_WITH"
    NEEDS = "NEEDS"


class Prop:
    # Used by several labels
    ID = "id"
    NAME_LV = "name_lv"
    NAME_EN = "name_en"
    CURRENCY = "currency"
    NOTE = "note"

    # Supplier
    NAME = "name"
    CITY = "city"
    COUNTRY = "country"
    INCOTERM = "incoterm"
    FREIGHT_PCT = "freight_pct"
    DEFAULT_LEAD_TIME_DAYS = "default_lead_time_days"

    # PriceList
    VALID_FROM = "valid_from"
    FILE = "file"
    IS_CURRENT = "is_current"

    # Offer
    ITEM_CODE = "item_code"
    DESCRIPTION = "description"
    SUPPLIER_UNIT = "supplier_unit"
    UNIT_PRICE = "unit_price"
    MOQ = "moq"
    LEAD_TIME_DAYS = "lead_time_days"
    PRODUCT_UNITS_PER_SUPPLIER_UNIT = "product_units_per_supplier_unit"
    PRICE_PER_PRODUCT_UNIT = "price_per_product_unit"
    MOQ_PRODUCT_UNITS = "moq_product_units"
    LANDED_COST_EUR = "landed_cost_eur"

    # Product
    SEARCH_TEXT = "search_text"
    UNIT = "unit"
    PACK_SIZE = "pack_size"
    RETAIL_PRICE_EUR = "retail_price_eur"
    IN_STOCK = "in_stock"

    # Job
    SIZE_UNIT = "size_unit"
    DESCRIPTION_EN = "description_en"

    # Assumption
    KEY = "key"
    VALUE = "value"

    # NEEDS
    QUANTITY_FIXED = "quantity_fixed"
    QUANTITY_PER_SIZE_UNIT = "quantity_per_size_unit"


# The properties of each label. The first one is the key.
NODE_PROPERTIES = {
    Label.SUPPLIER: (
        Prop.ID, Prop.NAME, Prop.CITY, Prop.COUNTRY, Prop.CURRENCY, Prop.INCOTERM,
        Prop.FREIGHT_PCT, Prop.DEFAULT_LEAD_TIME_DAYS),
    Label.PRICE_LIST: (
        Prop.ID, Prop.VALID_FROM, Prop.CURRENCY, Prop.FILE, Prop.IS_CURRENT),
    Label.OFFER: (
        Prop.ID, Prop.ITEM_CODE, Prop.DESCRIPTION, Prop.SUPPLIER_UNIT, Prop.UNIT_PRICE,
        Prop.CURRENCY, Prop.MOQ, Prop.LEAD_TIME_DAYS, Prop.PRODUCT_UNITS_PER_SUPPLIER_UNIT,
        Prop.PRICE_PER_PRODUCT_UNIT, Prop.MOQ_PRODUCT_UNITS, Prop.LANDED_COST_EUR),
    Label.PRODUCT: (
        Prop.ID, Prop.NAME_LV, Prop.NAME_EN, Prop.SEARCH_TEXT, Prop.UNIT, Prop.PACK_SIZE,
        Prop.RETAIL_PRICE_EUR, Prop.IN_STOCK),
    Label.CATEGORY: (Prop.ID, Prop.NAME_LV, Prop.NAME_EN),
    Label.JOB: (
        Prop.ID, Prop.NAME_LV, Prop.NAME_EN, Prop.SIZE_UNIT, Prop.DESCRIPTION_EN),
    Label.ASSUMPTION: (Prop.KEY, Prop.VALUE, Prop.NOTE),
}

LABELS = tuple(NODE_PROPERTIES)

# The property that identifies a node of each label.
KEY_PROPERTY = {label: properties[0] for label, properties in NODE_PROPERTIES.items()}

# Properties the loader calculates. Everything else is copied from a file.
CALCULATED_PROPERTIES = {
    Label.PRICE_LIST: (Prop.IS_CURRENT,),
    Label.OFFER: (
        Prop.ID, Prop.PRICE_PER_PRODUCT_UNIT, Prop.MOQ_PRODUCT_UNITS, Prop.LANDED_COST_EUR),
    Label.PRODUCT: (Prop.SEARCH_TEXT,),
}

# (start label, relationship type, end label). Each relationship is stored
# once, in this direction.
RELATIONSHIPS = (
    (Label.SUPPLIER, Rel.PUBLISHES, Label.PRICE_LIST),
    (Label.PRICE_LIST, Rel.REPLACES, Label.PRICE_LIST),
    (Label.PRICE_LIST, Rel.CONTAINS, Label.OFFER),
    (Label.OFFER, Rel.SUPERSEDES, Label.OFFER),
    (Label.OFFER, Rel.IS_FOR, Label.PRODUCT),
    (Label.PRODUCT, Rel.IN, Label.CATEGORY),
    (Label.CATEGORY, Rel.PART_OF, Label.CATEGORY),
    (Label.PRODUCT, Rel.ALTERNATIVE_TO, Label.PRODUCT),
    (Label.PRODUCT, Rel.USED_WITH, Label.PRODUCT),
    (Label.JOB, Rel.NEEDS, Label.PRODUCT),
)

RELATIONSHIP_TYPES = tuple(rel_type for _, rel_type, _ in RELATIONSHIPS)

# The properties of each relationship type that has any.
RELATIONSHIP_PROPERTIES = {
    Rel.ALTERNATIVE_TO: (Prop.NOTE,),
    Rel.USED_WITH: (Prop.NOTE,),
    Rel.NEEDS: (Prop.QUANTITY_FIXED, Prop.QUANTITY_PER_SIZE_UNIT, Prop.NOTE),
}

# Relationship types that are stored with a direction but always matched
# without one: MATCH (a)-[:ALTERNATIVE_TO]-(b).
UNDIRECTED_RELATIONSHIP_TYPES = (Rel.ALTERNATIVE_TO,)


# --------------------------------------------------------------------------
# Confidential and public side
# --------------------------------------------------------------------------

# Purchase data. A public tool never matches these labels and never follows
# these relationship types.
CONFIDENTIAL_LABELS = (Label.SUPPLIER, Label.PRICE_LIST, Label.OFFER)
PUBLIC_LABELS = tuple(label for label in LABELS if label not in CONFIDENTIAL_LABELS)

# Every relationship type with a confidential label at one end. IS_FOR ends at
# a public Product, but it starts at an Offer.
CONFIDENTIAL_RELATIONSHIP_TYPES = tuple(
    rel_type for start, rel_type, end in RELATIONSHIPS
    if start in CONFIDENTIAL_LABELS or end in CONFIDENTIAL_LABELS)
PUBLIC_RELATIONSHIP_TYPES = tuple(
    rel_type for rel_type in RELATIONSHIP_TYPES
    if rel_type not in CONFIDENTIAL_RELATIONSHIP_TYPES)


# --------------------------------------------------------------------------
# Constraints and indexes
# --------------------------------------------------------------------------

# One uniqueness constraint per label, on its key. A uniqueness constraint
# brings its own index. Named supplier_id, pricelist_id, ... assumption_key.
CONSTRAINT_STATEMENTS = tuple(
    f"CREATE CONSTRAINT {label.lower()}_{key} IF NOT EXISTS "
    f"FOR (n:{label}) REQUIRE n.{key} IS UNIQUE"
    for label, key in KEY_PROPERTY.items())

# The full-text index for product search. standard-folding removes diacritics
# from the stored text and from the query. The analyzer is fixed when the
# index is created.
FULLTEXT_INDEX = "product_name"
FULLTEXT_ANALYZER = "standard-folding"
FULLTEXT_LABEL = Label.PRODUCT
FULLTEXT_PROPERTIES = (Prop.NAME_LV, Prop.NAME_EN)

INDEX_STATEMENTS = (
    f"CREATE FULLTEXT INDEX {FULLTEXT_INDEX} IF NOT EXISTS "
    f"FOR (n:{FULLTEXT_LABEL}) "
    f"ON EACH [{', '.join(f'n.{name}' for name in FULLTEXT_PROPERTIES)}] "
    f"OPTIONS {{indexConfig: {{`fulltext.analyzer`: '{FULLTEXT_ANALYZER}'}}}}",
)

# Everything the loader runs before it loads data, in this order.
SCHEMA_STATEMENTS = CONSTRAINT_STATEMENTS + INDEX_STATEMENTS
