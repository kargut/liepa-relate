# Tools

The tools of the liepa-relate MCP server, as an MCP client sees them. This
file is written by `scripts/write_tools_doc.py` from the tool list of the
server and from one real call of each tool on `store/liepa-relate.rl`. Do not
edit it by hand: run the script again.

The server has two roles, chosen when it is started. The public role is for
an assistant that talks to customers. The owner role is for the shop owner
and adds the tools that read purchase data. [connect.md](connect.md) shows
how to start each role, and [security.md](security.md) describes the boundary
between them.

All data is invented for the demo. The suppliers are four demo factories, so
the purchase prices shown here are not confidential.

| Tool | Role | What it does |
|---|---|---|
| [`search_products`](#search_products) | public and owner | Find products in the shop's catalogue by words from their name. |
| [`get_product`](#get_product) | public and owner | Look up one product by its id: names, unit, pack size, retail price, stock status and category. |
| [`alternatives`](#alternatives) | public and owner | List the products that can replace a product. |
| [`goes_with`](#goes_with) | public and owner | List the products a customer normally also needs when buying a product, such as the adhesive and the grout for a tile. |
| [`list_jobs`](#list_jobs) | public and owner | List the repair jobs the shop has a materials list for, such as tiling a bathroom floor. |
| [`materials_for_job`](#materials_for_job) | public and owner | Work out what a repair job needs at a given size, and what that costs at retail prices. |
| [`compare_offers`](#compare_offers) | owner only | Compare the suppliers' current offers for one product at one order quantity: where to buy it, and what it costs. |
| [`single_source_products`](#single_source_products) | owner only | List the products the shop can buy from one supplier only, grouped by supplier. |
| [`price_changes`](#price_changes) | owner only | List the purchase prices that changed between each supplier's previous price list and its current one. |

## How to read this file

- **Description** is the text the model reads to decide when to call the
  tool. It is shown as the server sends it.
- **Parameters** come from the input schema of the tool.
- **Result** is the structured result of the example call, as JSON. A list
  with more than 6 entries is cut to its first 3 here, and a
  line below the result says which list and how long it is. The tool itself
  returns the whole list.
- Every tool only reads, and is marked read-only for the client.

## What the server tells the model first

A client reads these instructions when it connects, before any tool is called.

**The public role**

> This server is the product catalogue of a demo home repair shop in Latvia. All data is invented for the demo: there is no real shop, product or price behind it. Product ids look like P017 and come from search_products. Job ids look like J01 and come from list_jobs. Prices are retail prices in euros and include VAT. Units are gab (piece), iepak (pack), m, m2, kg and l.

**The owner role**

> This server is the product catalogue of a demo home repair shop in Latvia. All data is invented for the demo: there is no real shop, product or price behind it. Product ids look like P017 and come from search_products. Job ids look like J01 and come from list_jobs. Prices are retail prices in euros and include VAT. Units are gab (piece), iepak (pack), m, m2, kg and l. This connection is for the shop owner. It has three more tools, which read the shop's purchase data: compare_offers, single_source_products and price_changes. What they return is confidential: supplier names, purchase prices and landed costs are for the owner and not for customers. Supplier ids look like S2. Landed costs are in euros without VAT, and they rest on fixed demo values for exchange rates, freight and duty, which every result with a landed cost states.

## `search_products`

**Role:** public and owner

**Description**

```text
Find products in the shop's catalogue by words from their name.

Use it first whenever a customer names or describes a product. It is the only
way to get a product id, which the other product tools take. Do not use it for
a product whose id you already have (get_product), or to find what a repair job
needs (list_jobs, then materials_for_job).

Names are stored in Latvian and in English, and both are searched. Capital
letters and diacritics do not matter. A product is found when its names contain
every word you send. The search knows no grammar, so a word in another form
finds nothing: nails does not find "Wire nail", and flīzes does not find
"flīze". So send the stem of each word, in either language: nail, flīz. Start
with one or two words and add a word only to narrow a long list.

Returns the products found, each with product_id, name_lv, name_en, unit,
pack_size, retail_price_eur (for one unit, VAT included) and in_stock. Products
where every word begins a word of the name come first, then by product_id.
count is the number of products listed. When more products match than the
limit, more_available is true and hint says how to narrow the search. A search
that finds nothing returns an empty list, not an error.
```

**Parameters**

| Name | Type | Required | Description |
|---|---|---|---|
| `text` | string, at most 200 characters | yes | Words from the name of the product, in Latvian or English, with or without diacritics. Use word stems in both languages: nail, not nails. Example: flīz |
| `limit` | integer, 1 to 25 | no, default 10 | The largest number of products to return, from 1 to 25. Example: 10 |

**Example call**

A customer asks for tile adhesive, *flīžu līme*. The search uses two stems, typed without diacritics.

```json
{"text": "fliz lim"}
```

**Result**

```json
{
  "searched_words": ["fliz", "lim"],
  "count": 2,
  "more_available": false,
  "hint": null,
  "products": [
    {
      "product_id": "P005",
      "name_lv": "Flīžu līme, standarta, 25 kg",
      "name_en": "Tile adhesive, standard, 25 kg",
      "unit": "gab",
      "pack_size": null,
      "retail_price_eur": 7.9,
      "in_stock": false
    },
    {
      "product_id": "P006",
      "name_lv": "Flīžu līme, elastīga, 25 kg",
      "name_en": "Tile adhesive, flexible, 25 kg",
      "unit": "gab",
      "pack_size": null,
      "retail_price_eur": 13.9,
      "in_stock": true
    }
  ]
}
```

## `get_product`

**Role:** public and owner

**Description**

```text
Look up one product by its id: names, unit, pack size, retail price, stock
status and category.

Use it when you have a product id and need its current price, whether it is in
stock, or the category it belongs to. Do not use it to find a product by name:
search_products does that, and its results already carry the price and the
stock status.

Returns product_id, name_lv, name_en, unit, pack_size, retail_price_eur (for
one unit, VAT included), in_stock and category_path, which lists the product's
categories from the top-level category down to its own. When the product is out
of stock, stock_note says so and names the tool that finds a replacement.
Otherwise stock_note is null.
```

**Parameters**

| Name | Type | Required | Description |
|---|---|---|---|
| `product_id` | string | yes | The id of the product: the letter P and three digits. It comes from search_products. Example: P017 |

**Example call**

A product that is out of stock, so `stock_note` is set.

```json
{"product_id": "P002"}
```

**Result**

```json
{
  "product_id": "P002",
  "name_lv": "Grīdas flīze, akmens masas, bēša, 60x60 cm",
  "name_en": "Floor tile, porcelain, beige, 60x60 cm",
  "unit": "m2",
  "pack_size": null,
  "retail_price_eur": 18.9,
  "in_stock": false,
  "category_path": [
    {"category_id": "C01", "name_lv": "Flīzes un flīzēšana", "name_en": "Tiles and tiling"},
    {"category_id": "C02", "name_lv": "Flīzes", "name_en": "Tiles"}
  ],
  "stock_note": "Product P002 is out of stock. Call alternatives with product_id P002 to find products that can replace it."
}
```

## `alternatives`

**Role:** public and owner

**Description**

```text
List the products that can replace a product.

Use it when a product is out of stock, or when the customer wants something
similar, such as another colour, size or price. Do not use it for products that
are bought together with this one: goes_with does that.

Returns the product asked about and its alternatives, each with product_id,
name_lv, name_en, unit, pack_size, retail_price_eur (for one unit, VAT
included), in_stock and a note that says how it differs. Alternatives that are
in stock come first, then by product_id. count is the number of alternatives.
An empty list means the catalogue names no alternative for this product. That
is an answer, not an error.
```

**Parameters**

| Name | Type | Required | Description |
|---|---|---|---|
| `product_id` | string | yes | The id of the product to replace: the letter P and three digits. It comes from search_products. Example: P002 |

**Example call**

What can replace the product of the example above.

```json
{"product_id": "P002"}
```

**Result**

```json
{
  "product": {
    "product_id": "P002",
    "name_lv": "Grīdas flīze, akmens masas, bēša, 60x60 cm",
    "name_en": "Floor tile, porcelain, beige, 60x60 cm",
    "unit": "m2",
    "pack_size": null,
    "retail_price_eur": 18.9,
    "in_stock": false
  },
  "count": 1,
  "alternatives": [
    {
      "product_id": "P001",
      "name_lv": "Grīdas flīze, akmens masas, pelēka, 60x60 cm",
      "name_en": "Floor tile, porcelain, grey, 60x60 cm",
      "unit": "m2",
      "pack_size": null,
      "retail_price_eur": 18.9,
      "in_stock": true,
      "note": "same tile, different colour"
    }
  ]
}
```

## `goes_with`

**Role:** public and owner

**Description**

```text
List the products a customer normally also needs when buying a product, such
as the adhesive and the grout for a tile.

Use it once the customer has chosen a product, to say what else the work needs.
The link has a direction: a tile leads to its adhesive, and the adhesive does
not lead back to the tile. Do not use it to find a replacement for a product
(alternatives), or the whole materials list of a repair job (list_jobs, then
materials_for_job).

Returns the product asked about and the products that go with it, each with
product_id, name_lv, name_en, unit, pack_size, retail_price_eur (for one unit,
VAT included), in_stock and a note that says why it is needed. The list is
ordered by product_id, and count is its length. An empty list means the
catalogue names nothing that goes with this product. That is an answer, not an
error.
```

**Parameters**

| Name | Type | Required | Description |
|---|---|---|---|
| `product_id` | string | yes | The id of the product the customer is buying: the letter P and three digits. It comes from search_products. Example: P001 |

**Example call**

What a customer buying this floor tile also needs.

```json
{"product_id": "P001"}
```

**Result**

```json
{
  "product": {
    "product_id": "P001",
    "name_lv": "Grīdas flīze, akmens masas, pelēka, 60x60 cm",
    "name_en": "Floor tile, porcelain, grey, 60x60 cm",
    "unit": "m2",
    "pack_size": null,
    "retail_price_eur": 18.9,
    "in_stock": true
  },
  "count": 3,
  "goes_with": [
    {
      "product_id": "P006",
      "name_lv": "Flīžu līme, elastīga, 25 kg",
      "name_en": "Tile adhesive, flexible, 25 kg",
      "unit": "gab",
      "pack_size": null,
      "retail_price_eur": 13.9,
      "in_stock": true,
      "note": "porcelain tile needs flexible adhesive"
    },
    {
      "product_id": "P007",
      "name_lv": "Flīžu šuvotājs, pelēks, 2 kg",
      "name_en": "Tile grout, grey, 2 kg",
      "unit": "gab",
      "pack_size": null,
      "retail_price_eur": 5.9,
      "in_stock": true,
      "note": "grout for the joints, matching colour"
    },
    {
      "product_id": "P010",
      "name_lv": "Flīžu krustiņš, 3 mm",
      "name_en": "Tile spacer, 3 mm",
      "unit": "iepak",
      "pack_size": "200 gab",
      "retail_price_eur": 1.9,
      "in_stock": true,
      "note": "keeps 3 mm floor joints even"
    }
  ]
}
```

## `list_jobs`

**Role:** public and owner

**Description**

```text
List the repair jobs the shop has a materials list for, such as tiling a
bathroom floor.

Use it when a customer describes a piece of work and asks what it takes or what
it costs. Pick the job that fits and pass its job_id to materials_for_job. Call
it before materials_for_job, because a job id cannot be guessed. Do not use it
to find a single product: search_products does that. It takes no arguments.

Returns every job with job_id, name_lv, name_en, size_unit and description_en,
ordered by job_id. count is the number of jobs. size_unit is the unit of the
size that materials_for_job needs for the job, such as m2. It is null for a job
that has no size. description_en says what the job covers and what its size
measures.
```

**Parameters**

None.

**Example call**

Every job. `size_unit` is null for a job that needs the same materials every time.

```json
{}
```

**Result**

```json
{
  "count": 6,
  "jobs": [
    {
      "job_id": "J01",
      "name_lv": "Vannasistabas grīdas flīzēšana",
      "name_en": "Tile a bathroom floor",
      "size_unit": "m2",
      "description_en": "Lay porcelain floor tiles on a primed and waterproofed bathroom floor. Size is the floor area."
    },
    {
      "job_id": "J02",
      "name_lv": "Istabas sienu krāsošana",
      "name_en": "Paint the walls of a room",
      "size_unit": "m2",
      "description_en": "Fill small holes, prime the walls and paint them white in two coats. Size is the wall area to be painted."
    },
    {
      "job_id": "J03",
      "name_lv": "Lamināta grīdas ieklāšana",
      "name_en": "Lay a laminate floor",
      "size_unit": "m2",
      "description_en": "Lay a floating laminate floor on underlay and finish it with skirting boards. Size is the floor area."
    },
    {
      "job_id": "J04",
      "name_lv": "Ģipškartona starpsienas izbūve",
      "name_en": "Build a plasterboard partition wall",
      "size_unit": "m2",
      "description_en": "Build a partition up to 2.6 m high on 75 mm metal profiles, with one layer of plasterboard on each face and mineral wool inside. Size is the area of one face of the wall."
    },
    {
      "job_id": "J05",
      "name_lv": "Vannas šuves atjaunošana ar silikonu",
      "name_en": "Reseal a bathtub with silicone",
      "size_unit": null,
      "description_en": "Cut out the old sealant around a bathtub and apply a new bead of sanitary silicone."
    },
    {
      "job_id": "J06",
      "name_lv": "Sienas plaukta piestiprināšana",
      "name_en": "Hang a wall shelf",
      "size_unit": null,
      "description_en": "Fix one wall shelf to a solid wall with plugs and screws."
    }
  ]
}
```

## `materials_for_job`

**Role:** public and owner

**Description**

```text
Work out what a repair job needs at a given size, and what that costs at
retail prices.

Use it after list_jobs, when a customer asks what to buy for a job or what the
materials will cost. It knows only the jobs that list_jobs returns. For any
other work, find the products with search_products and goes_with.

Returns the job, the size used and one line per product. quantity_needed is
what the job uses, quantity is that rounded up to whole units to buy, and
line_cost_eur is quantity times retail_price_eur. total_cost_eur is the sum of
the lines, in euros with VAT. Each line also has in_stock and a note, which
says what the quantity is based on or that the product is a tool. Lines are
ordered by product_id, and count is their number. A job whose size_unit is null
needs the same materials every time: size is not used, and size_note says so.
```

**Parameters**

| Name | Type | Required | Description |
|---|---|---|---|
| `job_id` | string | yes | The id of the job: the letter J and two digits. It comes from list_jobs. Example: J01 |
| `size` | number | no | The size of the job, in the size_unit that list_jobs gives for it. Greater than 0 and at most 10000. Leave it out for a job whose size_unit is null. Example: 6 for a floor of 6 m2 |

**Example call**

Tiling a bathroom floor of 6 m².

```json
{"job_id": "J01", "size": 6}
```

**Result**

```json
{
  "job_id": "J01",
  "name_lv": "Vannasistabas grīdas flīzēšana",
  "name_en": "Tile a bathroom floor",
  "size": 6.0,
  "size_unit": "m2",
  "size_note": null,
  "count": 10,
  "total_cost_eur": 251.8,
  "lines": [
    {
      "product_id": "P001",
      "name_lv": "Grīdas flīze, akmens masas, pelēka, 60x60 cm",
      "name_en": "Floor tile, porcelain, grey, 60x60 cm",
      "quantity_needed": 6.6,
      "quantity": 7,
      "unit": "m2",
      "pack_size": null,
      "retail_price_eur": 18.9,
      "line_cost_eur": 132.3,
      "in_stock": true,
      "note": "floor area plus 10% for cuts and breakage"
    },
    {
      "product_id": "P006",
      "name_lv": "Flīžu līme, elastīga, 25 kg",
      "name_en": "Tile adhesive, flexible, 25 kg",
      "quantity_needed": 1.08,
      "quantity": 2,
      "unit": "gab",
      "pack_size": null,
      "retail_price_eur": 13.9,
      "line_cost_eur": 27.8,
      "in_stock": true,
      "note": "4.5 kg per m2, 25 kg bag"
    },
    {
      "product_id": "P007",
      "name_lv": "Flīžu šuvotājs, pelēks, 2 kg",
      "name_en": "Tile grout, grey, 2 kg",
      "quantity_needed": 0.9,
      "quantity": 1,
      "unit": "gab",
      "pack_size": null,
      "retail_price_eur": 5.9,
      "line_cost_eur": 5.9,
      "in_stock": true,
      "note": "0.3 kg per m2 for 3 mm joints, 2 kg bag, cautious figure"
    }
  ]
}
```

`lines` has 10 entries. The first 3 are shown.

## `compare_offers`

**Role:** owner only

**Description**

```text
Compare the suppliers' current offers for one product at one order quantity:
where to buy it, and what it costs.

Use it when the owner asks which supplier is cheapest for a product, what an
order would cost, or whether a quantity can be ordered at all. Do not use it
for retail prices (get_product), or to see which purchase prices went up or
down (price_changes). What it returns is confidential purchase data.

Landed cost is what one unit of the product costs the shop in euros once it
has arrived: the supplier's price converted to euros, plus freight and import
duty, without VAT. Minimum order quantity is the least a supplier accepts in
one order, given here in the product's unit, and an offer whose minimum is
above the quantity asked cannot be ordered. The quantity is in the product's
own unit, the one get_product returns as unit.

Returns the product and every offer on a current price list, cheapest landed
cost first. Each has supplier_id, supplier_name, item_code, unit_price and
currency as the supplier writes them, supplier_unit, moq_product_units,
lead_time_days, landed_cost_eur for one unit, total_landed_cost_eur for the
quantity, and orderable. summary names the cheapest offer that can be ordered,
and cheapest_orderable repeats it. When no offer can be ordered, summary says
so and gives the smallest minimum order. A product with no offers returns an
empty list, and summary says the shop has no supplier for it. That is an
answer, not an error. assumptions holds the exchange rate, freight and duty
behind the landed costs. They are fixed demo values and not real rates, so
say that when you give a landed cost.
```

**Parameters**

| Name | Type | Required | Description |
|---|---|---|---|
| `product_id` | string | yes | The id of the product to buy: the letter P and three digits. It comes from search_products. Example: P021 |
| `quantity` | number | yes | How much the shop wants to order, in the product's own unit: the unit that get_product returns for it, and not the supplier's cartons. Greater than 0 and at most 1000000. Example: 500 |

**Example call**

An order of 500 cartridges of sanitary silicone. The two cheapest offers cannot be ordered at this quantity.

```json
{"product_id": "P021", "quantity": 500}
```

**Result**

```json
{
  "product": {
    "product_id": "P021",
    "name_lv": "Sanitārais silikons, balts, 280 ml",
    "name_en": "Sanitary silicone, white, 280 ml",
    "unit": "gab",
    "pack_size": null,
    "retail_price_eur": 5.9,
    "in_stock": true
  },
  "quantity": 500.0,
  "count": 4,
  "orderable_count": 2,
  "summary": "The cheapest offer that can be ordered at a quantity of 500 is offer 3 in the list, from supplier S1: 1059.58 EUR landed for the whole quantity. The 2 cheaper offers cannot be ordered, because their minimum orders are above the quantity.",
  "cheapest_orderable": {
    "supplier_id": "S1",
    "supplier_name": "Demo Factory Foshan Tile & Stone",
    "item_code": "SS-280-WH",
    "unit_price": 46.8,
    "currency": "USD",
    "supplier_unit": "carton",
    "moq_product_units": 480.0,
    "lead_time_days": 35,
    "landed_cost_eur": 2.1191625,
    "total_landed_cost_eur": 1059.58,
    "orderable": true
  },
  "smallest_moq_product_units": 480.0,
  "offers": [
    {
      "supplier_id": "S3",
      "supplier_name": "Demo Factory Ningbo Paint & Sealants",
      "item_code": "NB.SIL.280.W",
      "unit_price": 1.14,
      "currency": "USD",
      "supplier_unit": "pc",
      "moq_product_units": 2400.0,
      "lead_time_days": 25,
      "landed_cost_eur": 1.238895,
      "total_landed_cost_eur": 619.45,
      "orderable": false
    },
    {
      "supplier_id": "S2",
      "supplier_name": "Demo Factory Yiwu General Hardware",
      "item_code": "YW11020",
      "unit_price": 228.0,
      "currency": "CNY",
      "supplier_unit": "ctn",
      "moq_product_units": 720.0,
      "lead_time_days": 60,
      "landed_cost_eur": 1.5561,
      "total_landed_cost_eur": 778.05,
      "orderable": false
    },
    {
      "supplier_id": "S1",
      "supplier_name": "Demo Factory Foshan Tile & Stone",
      "item_code": "SS-280-WH",
      "unit_price": 46.8,
      "currency": "USD",
      "supplier_unit": "carton",
      "moq_product_units": 480.0,
      "lead_time_days": 35,
      "landed_cost_eur": 2.1191625,
      "total_landed_cost_eur": 1059.58,
      "orderable": true
    },
    {
      "supplier_id": "S4",
      "supplier_name": "Demo Factory Linyi Boards & Flooring",
      "item_code": "LY-C-2280",
      "unit_price": 2.5,
      "currency": "USD",
      "supplier_unit": "PC",
      "moq_product_units": 480.0,
      "lead_time_days": 35,
      "landed_cost_eur": 2.3625,
      "total_landed_cost_eur": 1181.25,
      "orderable": true
    }
  ],
  "assumptions": {
    "statement": "The exchange rates, freight percentages and duty in this block are fixed demo values and not real or current rates. A landed cost is the supplier's price for one unit of the product, converted to euros at the exchange rate, plus freight, plus duty on price and freight. VAT is not included.",
    "suppliers": [
      {
        "supplier_id": "S1",
        "supplier_name": "Demo Factory Foshan Tile & Stone",
        "currency": "USD",
        "eur_per_currency_unit": 0.9,
        "freight_pct": 15.0,
        "duty_pct": 5.0
      },
      {
        "supplier_id": "S2",
        "supplier_name": "Demo Factory Yiwu General Hardware",
        "currency": "CNY",
        "eur_per_currency_unit": 0.13,
        "freight_pct": 20.0,
        "duty_pct": 5.0
      },
      {
        "supplier_id": "S3",
        "supplier_name": "Demo Factory Ningbo Paint & Sealants",
        "currency": "USD",
        "eur_per_currency_unit": 0.9,
        "freight_pct": 15.0,
        "duty_pct": 5.0
      },
      {
        "supplier_id": "S4",
        "supplier_name": "Demo Factory Linyi Boards & Flooring",
        "currency": "USD",
        "eur_per_currency_unit": 0.9,
        "freight_pct": 0.0,
        "duty_pct": 5.0
      }
    ]
  }
}
```

## `single_source_products`

**Role:** owner only

**Description**

```text
List the products the shop can buy from one supplier only, grouped by
supplier.

Use it when the owner asks about supply risk: which products have no second
source, or what the shop would lose if one supplier stopped delivering. Do not
use it to compare prices: compare_offers does that for one product. It takes
no arguments. What it returns is confidential purchase data.

A product is listed when exactly one supplier has it on its current price
list. A product that no supplier has is not listed, because it depends on no
supplier: compare_offers returns an empty list for it.

Returns the suppliers that are the only source of some product, by
supplier_id. Each has supplier_name, its products by product_id with name_lv
and name_en, and count, the number of those products. At the top, count is
the number of products over all suppliers and supplier_count the number of
suppliers.
```

**Parameters**

None.

**Example call**

The products that depend on one supplier.

```json
{}
```

**Result**

```json
{
  "count": 15,
  "supplier_count": 4,
  "suppliers": [
    {
      "supplier_id": "S1",
      "supplier_name": "Demo Factory Foshan Tile & Stone",
      "count": 2,
      "products": [
        {"product_id": "P002", "name_lv": "Grīdas flīze, akmens masas, bēša, 60x60 cm", "name_en": "Floor tile, porcelain, beige, 60x60 cm"},
        {"product_id": "P003", "name_lv": "Grīdas flīze, akmens masas, pelēka, 30x30 cm", "name_en": "Floor tile, porcelain, grey, 30x30 cm"}
      ]
    },
    {
      "supplier_id": "S2",
      "supplier_name": "Demo Factory Yiwu General Hardware",
      "count": 3,
      "products": [
        {"product_id": "P034", "name_lv": "Būvnagla, 3x70 mm", "name_en": "Wire nail, 3x70 mm"},
        {"product_id": "P037", "name_lv": "Dībelis ar skrūvi, 8x60 mm", "name_en": "Wall plug with screw, 8x60 mm"},
        {"product_id": "P046", "name_lv": "Skrūvgriezis, krustveida PH2, 100 mm", "name_en": "Screwdriver, cross-head PH2, 100 mm"}
      ]
    },
    {
      "supplier_id": "S3",
      "supplier_name": "Demo Factory Ningbo Paint & Sealants",
      "count": 3,
      "products": [
        {"product_id": "P012", "name_lv": "Iekšdarbu krāsa, balta, matēta, 10 l", "name_en": "Interior wall paint, white, matt, 10 l"},
        {"product_id": "P013", "name_lv": "Krāsa mitrām telpām, balta, pusmatēta, 5 l", "name_en": "Paint for damp rooms, white, semi-matt, 5 l"},
        {"product_id": "P028", "name_lv": "Nobeiguma špaktele, gatava, 5 kg", "name_en": "Finishing filler, ready-mixed, 5 kg"}
      ]
    },
    {
      "supplier_id": "S4",
      "supplier_name": "Demo Factory Linyi Boards & Flooring",
      "count": 7,
      "products": [
        {"product_id": "P051", "name_lv": "Statņu profils CW 75, 3 m", "name_en": "Stud profile CW 75, 3 m"},
        {"product_id": "P052", "name_lv": "Vadotņu profils UW 75, 3 m", "name_en": "Track profile UW 75, 3 m"},
        {"product_id": "P055", "name_lv": "OSB plāksne, 12x1250x2500 mm", "name_en": "OSB board, 12x1250x2500 mm"}
      ]
    }
  ]
}
```

`suppliers[3].products` has 7 entries. The first 3 are shown.

## `price_changes`

**Role:** owner only

**Description**

```text
List the purchase prices that changed between each supplier's previous
price list and its current one.

Use it when the owner asks what got more expensive or cheaper to buy, or how
much a supplier raised its prices. Do not use it to choose where to buy:
compare_offers does that. It takes no arguments. What it returns is
confidential purchase data.

Returns one entry per item whose price differs between the two lists, from the
largest rise to the largest cut. Each has supplier_id, supplier_name,
item_code, the product_id and name_en of the shop's product,
previous_unit_price and unit_price in the supplier's currency, change_pct
(positive for a rise, negative for a cut), and previous_valid_from and
valid_from, the dates from which the two lists apply. count is the number of
entries, rise_count and cut_count split it. The prices are the suppliers' own,
for one unit as the supplier sells the item. They are not landed costs and not
in euros, so compare a price only with the same item's other price. An item
that is new on the current list, or was dropped from it, is not listed.
```

**Parameters**

None.

**Example call**

Every purchase price that differs between the two lists of a supplier.

```json
{}
```

**Result**

```json
{
  "count": 44,
  "rise_count": 32,
  "cut_count": 12,
  "changes": [
    {
      "supplier_id": "S1",
      "supplier_name": "Demo Factory Foshan Tile & Stone",
      "item_code": "WP-5KG-GY",
      "product_id": "P029",
      "name_en": "Liquid waterproofing membrane, 5 kg",
      "previous_unit_price": 8.2,
      "unit_price": 9.43,
      "currency": "USD",
      "change_pct": 15.0,
      "previous_valid_from": "2026-03-01",
      "valid_from": "2026-09-01"
    },
    {
      "supplier_id": "S1",
      "supplier_name": "Demo Factory Foshan Tile & Stone",
      "item_code": "FT-6060-GR",
      "product_id": "P001",
      "name_en": "Floor tile, porcelain, grey, 60x60 cm",
      "previous_unit_price": 6.0,
      "unit_price": 6.89,
      "currency": "USD",
      "change_pct": 14.83,
      "previous_valid_from": "2026-03-01",
      "valid_from": "2026-09-01"
    },
    {
      "supplier_id": "S2",
      "supplier_name": "Demo Factory Yiwu General Hardware",
      "item_code": "YW10850",
      "product_id": "P047",
      "name_en": "Carpenter's hammer, 500 g",
      "previous_unit_price": 336.0,
      "unit_price": 385.73,
      "currency": "CNY",
      "change_pct": 14.8,
      "previous_valid_from": "2026-03-01",
      "valid_from": "2026-09-01"
    }
  ]
}
```

`changes` has 44 entries. The first 3 are shown.

## An error

A call that cannot be answered returns an error result and no structured data. Its text says what was wrong and what to do next. This is the result of `get_product` with these arguments:

```json
{"product_id": "P999"}
```

```text
Error executing tool get_product: There is no product P999. Find the id of a product with search_products.
```
