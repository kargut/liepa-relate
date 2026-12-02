// Question: Which current offers exist for this product at this quantity,
// cheapest landed cost first?
//
// Parameters:
//   $product_id  the product, such as P001
//   $quantity    how many product units the shop wants to order
//
// Owner query: it reads the confidential side.
//
// One row per offer on a current price list. landed_cost_eur is the cost of
// one product unit in euros, without VAT, as the loader stored it.
// total_landed_cost_eur is that cost for the whole quantity, in cents.
// moq_product_units is the minimum order in product units. An offer whose
// minimum order is above the quantity is returned too, with orderable false.
//
// The total is rounded to eight decimals before it is rounded to cents. In
// floats 2000 * 7.4877075 is 14975.414999999999, which alone would round to
// 14975.41 where the exact 14975.415 rounds to 14975.42.

MATCH (s:Supplier)-[:PUBLISHES]->(:PriceList {is_current: true})
      -[:CONTAINS]->(o:Offer)-[:IS_FOR]->(:Product {id: $product_id})
RETURN s.id AS supplier_id,
       s.name AS supplier_name,
       o.item_code AS item_code,
       o.unit_price AS unit_price,
       o.currency AS currency,
       o.supplier_unit AS supplier_unit,
       o.moq_product_units AS moq_product_units,
       o.lead_time_days AS lead_time_days,
       o.landed_cost_eur AS landed_cost_eur,
       round(round($quantity * o.landed_cost_eur, 8), 2) AS total_landed_cost_eur,
       o.moq_product_units <= $quantity AS orderable
ORDER BY landed_cost_eur, supplier_id, item_code
