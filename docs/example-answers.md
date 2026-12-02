# Example answers

One worked example for each query in `queries/`, run on the store
`store/liepa-relate.rl`. This file is written by
`scripts/write_example_answers.py` from what the queries returned. Do not
edit it by hand: run the script again.

All data is invented for the demo. The suppliers are the four demo factories,
so the purchase prices shown here are not confidential. In the real use of
the project, the first four queries are for the shop owner only.

Columns are named as the queries return them. Amounts ending in `_eur` are in
euros. `landed_cost_eur` is the cost of one product unit once it has arrived,
without VAT; it is shown here with four decimals and stored with full
precision. Retail prices include VAT.

## `compare_offers`

**Question:** Which current offers exist for this product at this quantity, cheapest landed cost first?

**Parameters:** `product_id` = `P021`, `quantity` = `500`

Product `P021` is the white sanitary silicone, and the shop wants 500 cartridges. The cheapest offer is not always one that can be ordered: `orderable` is `no` where the minimum order in `moq_product_units` is above the quantity.

| `supplier_id` | `supplier_name` | `item_code` | `unit_price` | `currency` | `supplier_unit` | `moq_product_units` | `lead_time_days` | `landed_cost_eur` | `total_landed_cost_eur` | `orderable` |
|---|---|---|---:|---|---|---:|---:|---:|---:|---|
| S3 | Demo Factory Ningbo Paint & Sealants | NB.SIL.280.W | 1.14 | USD | pc | 2400 | 25 | 1.2389 | 619.45 | no |
| S2 | Demo Factory Yiwu General Hardware | YW11020 | 228.00 | CNY | ctn | 720 | 60 | 1.5561 | 778.05 | no |
| S1 | Demo Factory Foshan Tile & Stone | SS-280-WH | 46.80 | USD | carton | 480 | 35 | 2.1192 | 1059.58 | yes |
| S4 | Demo Factory Linyi Boards & Flooring | LY-C-2280 | 2.50 | USD | PC | 480 | 35 | 2.3625 | 1181.25 | yes |

## `single_source_products`

**Question:** Which products have a current offer from exactly one supplier?

**Parameters:** none

These products are on the current price list of one supplier only. If that supplier drops the item, the shop has no second source.

| `product_id` | `name_lv` | `name_en` | `supplier_id` | `supplier_name` |
|---|---|---|---|---|
| P002 | Grīdas flīze, akmens masas, bēša, 60x60 cm | Floor tile, porcelain, beige, 60x60 cm | S1 | Demo Factory Foshan Tile & Stone |
| P003 | Grīdas flīze, akmens masas, pelēka, 30x30 cm | Floor tile, porcelain, grey, 30x30 cm | S1 | Demo Factory Foshan Tile & Stone |
| P012 | Iekšdarbu krāsa, balta, matēta, 10 l | Interior wall paint, white, matt, 10 l | S3 | Demo Factory Ningbo Paint & Sealants |
| P013 | Krāsa mitrām telpām, balta, pusmatēta, 5 l | Paint for damp rooms, white, semi-matt, 5 l | S3 | Demo Factory Ningbo Paint & Sealants |
| P028 | Nobeiguma špaktele, gatava, 5 kg | Finishing filler, ready-mixed, 5 kg | S3 | Demo Factory Ningbo Paint & Sealants |
| P034 | Būvnagla, 3x70 mm | Wire nail, 3x70 mm | S2 | Demo Factory Yiwu General Hardware |
| P037 | Dībelis ar skrūvi, 8x60 mm | Wall plug with screw, 8x60 mm | S2 | Demo Factory Yiwu General Hardware |
| P046 | Skrūvgriezis, krustveida PH2, 100 mm | Screwdriver, cross-head PH2, 100 mm | S2 | Demo Factory Yiwu General Hardware |
| P051 | Statņu profils CW 75, 3 m | Stud profile CW 75, 3 m | S4 | Demo Factory Linyi Boards & Flooring |
| P052 | Vadotņu profils UW 75, 3 m | Track profile UW 75, 3 m | S4 | Demo Factory Linyi Boards & Flooring |
| P055 | OSB plāksne, 12x1250x2500 mm | OSB board, 12x1250x2500 mm | S4 | Demo Factory Linyi Boards & Flooring |
| P056 | OSB plāksne, 18x1250x2500 mm | OSB board, 18x1250x2500 mm | S4 | Demo Factory Linyi Boards & Flooring |
| P058 | Lamināts, ozola dekors, 8 mm, 32. klase | Laminate flooring, oak decor, 8 mm, class 32 | S4 | Demo Factory Linyi Boards & Flooring |
| P059 | Lamināts, ozola dekors, 10 mm, 32. klase | Laminate flooring, oak decor, 10 mm, class 32 | S4 | Demo Factory Linyi Boards & Flooring |
| P062 | Grīdlīste, MDF, balta, 60 mm, 2,4 m | Skirting board, MDF, white, 60 mm, 2.4 m | S4 | Demo Factory Linyi Boards & Flooring |

## `price_changes`

**Question:** Which current offers changed in price compared with the offer they supersede, and by what percentage?

**Parameters:** none

Every item whose price on the current list differs from its price on the list before. The largest rise comes first and the largest cut last. `previous_valid_from` and `valid_from` are the dates of the two lists.

| `supplier_id` | `supplier_name` | `item_code` | `product_id` | `name_en` | `previous_unit_price` | `unit_price` | `currency` | `change_pct` | `previous_valid_from` | `valid_from` |
|---|---|---|---|---|---:|---:|---|---:|---|---|
| S1 | Demo Factory Foshan Tile & Stone | WP-5KG-GY | P029 | Liquid waterproofing membrane, 5 kg | 8.20 | 9.43 | USD | +15.00 | 2026-03-01 | 2026-09-01 |
| S1 | Demo Factory Foshan Tile & Stone | FT-6060-GR | P001 | Floor tile, porcelain, grey, 60x60 cm | 6.00 | 6.89 | USD | +14.83 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10850 | P047 | Carpenter's hammer, 500 g | 336.00 | 385.73 | CNY | +14.80 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-H-3808 | P038 | Notched trowel, 8 mm notch | 2.95 | 3.37 | USD | +14.24 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10842 | P046 | Screwdriver, cross-head PH2, 100 mm | 720.00 | 822.24 | CNY | +14.20 | 2026-03-01 | 2026-09-01 |
| S1 | Demo Factory Foshan Tile & Stone | TA-C1T-25 | P005 | Tile adhesive, standard, 25 kg | 2.20 | 2.51 | USD | +14.09 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.PRM.5.DP | P014 | Deep-penetrating primer, 5 l | 2.90 | 3.28 | USD | +13.10 | 2026-03-01 | 2026-09-01 |
| S1 | Demo Factory Foshan Tile & Stone | TA-C2TE-25 | P006 | Tile adhesive, flexible, 25 kg | 216.00 | 243.43 | USD | +12.70 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-C-2105 | P005 | Tile adhesive, standard, 25 kg | 3.40 | 3.81 | USD | +12.06 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.ACC.CG.9 | P042 | Caulking gun, skeleton type | 1.45 | 1.62 | USD | +11.72 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW11021 | P022 | Sanitary silicone, clear, 280 ml | 235.20 | 261.07 | CNY | +11.00 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-H-3906 | P043 | Spirit level, 60 cm | 4.30 | 4.73 | USD | +10.00 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10910 | P063 | Skirting board, PVC, oak decor, 55 mm, 2.5 m | 120.00 | 131.64 | CNY | +9.70 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10860 | P048 | Hand saw, 450 mm | 360.00 | 394.20 | CNY | +9.50 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-C-2290 | P025 | Grab adhesive, white, 290 ml | 2.05 | 2.24 | USD | +9.27 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-F-4108 | P058 | Laminate flooring, oak decor, 8 mm, class 32 | 8.74 | 9.54 | USD | +9.15 | 2026-03-01 | 2026-09-01 |
| S1 | Demo Factory Foshan Tile & Stone | GF-240-RB | P040 | Rubber grout float, 240x100 mm | 1.55 | 1.69 | USD | +9.03 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.WPM.5.GY | P029 | Liquid waterproofing membrane, 5 kg | 7.60 | 8.28 | USD | +8.95 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10760 | P018 | Painter's tape, 30 mm x 50 m | 324.00 | 351.86 | CNY | +8.60 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.SIL.280.W | P021 | Sanitary silicone, white, 280 ml | 1.05 | 1.14 | USD | +8.57 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10630 | P037 | Wall plug with screw, 8x60 mm | 320.00 | 347.20 | CNY | +8.50 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.TAD.25.C1 | P005 | Tile adhesive, standard, 25 kg | 2.90 | 3.14 | USD | +8.28 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-F-4110 | P059 | Laminate flooring, oak decor, 10 mm, class 32 | 9.88 | 10.69 | USD | +8.20 | 2026-03-01 | 2026-09-01 |
| S1 | Demo Factory Foshan Tile & Stone | UL-5MM-XPS | P061 | Laminate underlay, XPS, 5 mm | 34.00 | 36.41 | USD | +7.09 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-F-4205 | P061 | Laminate underlay, XPS, 5 mm | 4.20 | 4.49 | USD | +6.90 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-P-5160 | P020 | Paint brush, flat, 50 mm | 1.05 | 1.12 | USD | +6.67 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10512 | P033 | Wood screw, 4.5x60 mm | 78.00 | 82.45 | CNY | +5.71 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-B-1420 | P053 | Joint tape, fibreglass mesh, 48 mm x 20 m | 1.05 | 1.10 | USD | +4.76 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-H-3708 | P036 | Nylon wall plug, 8x40 mm | 33.00 | 34.49 | USD | +4.52 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.ACC.GF.240 | P040 | Rubber grout float, 240x100 mm | 1.60 | 1.67 | USD | +4.38 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.SIL.280.C | P022 | Sanitary silicone, clear, 280 ml | 1.05 | 1.09 | USD | +3.81 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-C-2110 | P006 | Tile adhesive, flexible, 25 kg | 5.60 | 5.78 | USD | +3.21 | 2026-03-01 | 2026-09-01 |
| S1 | Demo Factory Foshan Tile & Stone | CG-9IN-SK | P042 | Caulking gun, skeleton type | 1.60 | 1.56 | USD | -2.50 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.ADH.290.W | P025 | Grab adhesive, white, 290 ml | 1.35 | 1.30 | USD | -3.70 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-C-2425 | P027 | Plasterboard joint filler, 25 kg | 6.60 | 6.34 | USD | -3.94 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-H-3402 | P009 | Tile spacer, 2 mm | 40.00 | 38.40 | USD | -4.00 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10311 | P009 | Tile spacer, 2 mm | 280.00 | 266.28 | CNY | -4.90 | 2026-03-01 | 2026-09-01 |
| S1 | Demo Factory Foshan Tile & Stone | LK-22PC-ST | P064 | Laminate installation kit, 22 pieces | 2.20 | 2.08 | USD | -5.45 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-F-4355 | P063 | Skirting board, PVC, oak decor, 55 mm, 2.5 m | 32.00 | 30.21 | USD | -5.59 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10555 | P020 | Paint brush, flat, 50 mm | 468.00 | 440.86 | CNY | -5.80 | 2026-03-01 | 2026-09-01 |
| S4 | Demo Factory Linyi Boards & Flooring | LY-B-1250 | P055 | OSB board, 12x1250x2500 mm | 6.90 | 6.43 | USD | -6.81 | 2026-03-01 | 2026-09-01 |
| S2 | Demo Factory Yiwu General Hardware | YW10541 | P016 | Paint roller with handle, 25 cm | 456.00 | 422.71 | CNY | -7.30 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.EMU.5.W | P011 | Interior wall paint, white, matt, 5 l | 6.80 | 6.27 | USD | -7.79 | 2026-03-01 | 2026-09-01 |
| S3 | Demo Factory Ningbo Paint & Sealants | NB.BTH.5.W | P013 | Paint for damp rooms, white, semi-matt, 5 l | 10.20 | 9.40 | USD | -7.84 | 2026-03-01 | 2026-09-01 |

## `landed_cost_assumptions`

**Question:** Which fixed demo values does the landed cost of each supplier's offers rest on?

**Parameters:** none

What `landed_cost_eur` was calculated from, for each supplier: the exchange rate of its currency, its freight percentage and the import duty. All of them are fixed demo values and not real or current rates.

| `supplier_id` | `supplier_name` | `currency` | `eur_per_currency_unit` | `freight_pct` | `duty_pct` |
|---|---|---|---:|---:|---:|
| S1 | Demo Factory Foshan Tile & Stone | USD | 0.9 | 15 | 5 |
| S2 | Demo Factory Yiwu General Hardware | CNY | 0.13 | 20 | 5 |
| S3 | Demo Factory Ningbo Paint & Sealants | USD | 0.9 | 15 | 5 |
| S4 | Demo Factory Linyi Boards & Flooring | USD | 0.9 | 0 | 5 |

## `materials_for_job`

**Question:** What does this job need at this size, in what quantity rounded up to whole product units, at what retail cost per line?

**Parameters:** `job_id` = `J01`, `size` = `6`

Job `J01` is tiling a bathroom floor, here of 6 m². `quantity_needed` is what the job uses, and `quantity` is that rounded up to whole product units.

| `product_id` | `name_lv` | `name_en` | `quantity_needed` | `quantity` | `unit` | `pack_size` | `retail_price_eur` | `line_cost_eur` | `in_stock` | `note` |
|---|---|---|---:|---:|---|---|---:|---:|---|---|
| P001 | Grīdas flīze, akmens masas, pelēka, 60x60 cm | Floor tile, porcelain, grey, 60x60 cm | 6.6 | 7 | m2 |  | 18.90 | 132.30 | yes | floor area plus 10% for cuts and breakage |
| P006 | Flīžu līme, elastīga, 25 kg | Tile adhesive, flexible, 25 kg | 1.08 | 2 | gab |  | 13.90 | 27.80 | yes | 4.5 kg per m2, 25 kg bag |
| P007 | Flīžu šuvotājs, pelēks, 2 kg | Tile grout, grey, 2 kg | 0.9 | 1 | gab |  | 5.90 | 5.90 | yes | 0.3 kg per m2 for 3 mm joints, 2 kg bag, cautious figure |
| P010 | Flīžu krustiņš, 3 mm | Tile spacer, 3 mm | 0.36 | 1 | iepak | 200 gab | 1.90 | 1.90 | yes | about 12 spacers per m2 for 60x60 cm tiles, 200 per pack |
| P014 | Dziļumgrunts, 5 l | Deep-penetrating primer, 5 l | 0.18 | 1 | gab |  | 9.90 | 9.90 | yes | 0.15 l per m2 in one coat, 5 l can |
| P020 | Ota, plakana, 50 mm | Paint brush, flat, 50 mm | 1 | 1 | gab |  | 2.50 | 2.50 | yes | tool, applies the primer and the waterproofing |
| P029 | Hidroizolācijas mastika, 5 kg | Liquid waterproofing membrane, 5 kg | 1.5 | 2 | gab |  | 24.90 | 49.80 | yes | 1.25 kg per m2 in two coats, 5 kg tub, cautious figure |
| P039 | Zobotā ķelle, zobs 10 mm | Notched trowel, 10 mm notch | 1 | 1 | gab |  | 6.90 | 6.90 | yes | tool, 10 mm notch for 60x60 cm tiles |
| P040 | Gumijas rīvdēlis šuvošanai, 240x100 mm | Rubber grout float, 240x100 mm | 1 | 1 | gab |  | 4.90 | 4.90 | yes | tool, works the grout into the joints |
| P043 | Līmeņrādis, 60 cm | Spirit level, 60 cm | 1 | 1 | gab |  | 9.90 | 9.90 | yes | tool, checks that the tiles lie flat |

The caller adds up `line_cost_eur`: 251.80 EUR for the 10 lines.

## `alternatives`

**Question:** What can replace this product, and is each alternative in stock?

**Parameters:** `product_id` = `P002`

Product `P002` is the beige floor tile, which is out of stock. The relationship is stored from `P001` to `P002`, and the query finds it from either end.

| `product_id` | `name_lv` | `name_en` | `unit` | `pack_size` | `retail_price_eur` | `in_stock` | `note` |
|---|---|---|---|---|---:|---|---|
| P001 | Grīdas flīze, akmens masas, pelēka, 60x60 cm | Floor tile, porcelain, grey, 60x60 cm | m2 |  | 18.90 | yes | same tile, different colour |

## `goes_with`

**Question:** What is normally used with this product?

**Parameters:** `product_id` = `P002`

What a customer buying the beige floor tile `P002` normally also needs.

| `product_id` | `name_lv` | `name_en` | `unit` | `pack_size` | `retail_price_eur` | `in_stock` | `note` |
|---|---|---|---|---|---:|---|---|
| P006 | Flīžu līme, elastīga, 25 kg | Tile adhesive, flexible, 25 kg | gab |  | 13.90 | yes | porcelain tile needs flexible adhesive |
| P010 | Flīžu krustiņš, 3 mm | Tile spacer, 3 mm | iepak | 200 gab | 1.90 | yes | keeps 3 mm floor joints even |

## `search_products`

**Question:** Which products match this search text?

**Parameters:** `text` = `skruv`, `limit` = `10`

A customer types `skrūv`, the stem of *skrūve* (screw). The caller folds it to `skruv`. Products with a word that begins with it come first, with `starts_word` `yes`. After them come the products that have it inside a compound such as *kokskrūve* (wood screw), which a full-text search alone does not find.

| `product_id` | `name_lv` | `name_en` | `unit` | `pack_size` | `retail_price_eur` | `in_stock` | `starts_word` |
|---|---|---|---|---|---:|---|---|
| P030 | Ģipškartona skrūve, 3,5x25 mm | Drywall screw, 3.5x25 mm | iepak | 200 gab | 2.90 | no | yes |
| P031 | Ģipškartona skrūve, 3,5x35 mm | Drywall screw, 3.5x35 mm | iepak | 200 gab | 3.50 | yes | yes |
| P037 | Dībelis ar skrūvi, 8x60 mm | Wall plug with screw, 8x60 mm | iepak | 10 gab | 2.20 | yes | yes |
| P046 | Skrūvgriezis, krustveida PH2, 100 mm | Screwdriver, cross-head PH2, 100 mm | gab |  | 3.90 | yes | yes |
| P032 | Kokskrūve, 4,5x40 mm | Wood screw, 4.5x40 mm | iepak | 100 gab | 3.90 | yes | no |
| P033 | Kokskrūve, 4,5x60 mm | Wood screw, 4.5x60 mm | iepak | 100 gab | 5.50 | yes | no |

## `get_product`

**Question:** What is this product: its names, unit, pack size, retail price, stock status and category?

**Parameters:** `product_id` = `P009`

Product `P009` is a tile spacer, sold by the pack. `category_path` lists its categories from the top-level category down to its own.

| `product_id` | `name_lv` | `name_en` | `unit` | `pack_size` | `retail_price_eur` | `in_stock` | `category_path` |
|---|---|---|---|---|---:|---|---|
| P009 | Flīžu krustiņš, 2 mm | Tile spacer, 2 mm | iepak | 200 gab | 1.90 | yes | C01 Tiles and tiling > C03 Tiling materials |

## `list_jobs`

**Question:** Which jobs does the shop have a materials list for?

**Parameters:** none

The jobs that `materials_for_job` can work out. `size_unit` is empty for a job that needs the same materials every time.

| `job_id` | `name_lv` | `name_en` | `size_unit` | `description_en` |
|---|---|---|---|---|
| J01 | Vannasistabas grīdas flīzēšana | Tile a bathroom floor | m2 | Lay porcelain floor tiles on a primed and waterproofed bathroom floor. Size is the floor area. |
| J02 | Istabas sienu krāsošana | Paint the walls of a room | m2 | Fill small holes, prime the walls and paint them white in two coats. Size is the wall area to be painted. |
| J03 | Lamināta grīdas ieklāšana | Lay a laminate floor | m2 | Lay a floating laminate floor on underlay and finish it with skirting boards. Size is the floor area. |
| J04 | Ģipškartona starpsienas izbūve | Build a plasterboard partition wall | m2 | Build a partition up to 2.6 m high on 75 mm metal profiles, with one layer of plasterboard on each face and mineral wool inside. Size is the area of one face of the wall. |
| J05 | Vannas šuves atjaunošana ar silikonu | Reseal a bathtub with silicone |  | Cut out the old sealant around a bathtub and apply a new bead of sanitary silicone. |
| J06 | Sienas plaukta piestiprināšana | Hang a wall shelf |  | Fix one wall shelf to a solid wall with plugs and screws. |
