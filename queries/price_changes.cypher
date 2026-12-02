// Question: Which current offers changed in price compared with the offer
// they supersede, and by what percentage?
//
// Parameters: none
//
// Owner query: it reads the confidential side.
//
// One row per offer on a current price list whose unit price differs from
// the same item on the list it replaces. change_pct is positive for a price
// rise, and the largest rise comes first. previous_valid_from and valid_from
// are the dates of the replaced list and of the current list, as YYYY-MM-DD.
//
// The percentage is rounded to eight decimals before it is rounded to two.
// In floats the change from 1.60 to 1.67 is 4.37499999999999, which alone
// would round to 4.37 where the exact 4.375 rounds to 4.38.

MATCH (s:Supplier)-[:PUBLISHES]->(l:PriceList {is_current: true})
      -[:CONTAINS]->(cur:Offer)-[:SUPERSEDES]->(prev:Offer)
WHERE cur.unit_price <> prev.unit_price
MATCH (cur)-[:IS_FOR]->(p:Product)
MATCH (l)-[:REPLACES]->(replaced:PriceList)
RETURN s.id AS supplier_id,
       s.name AS supplier_name,
       cur.item_code AS item_code,
       p.id AS product_id,
       p.name_en AS name_en,
       prev.unit_price AS previous_unit_price,
       cur.unit_price AS unit_price,
       cur.currency AS currency,
       round(round((cur.unit_price - prev.unit_price) / prev.unit_price * 100, 8), 2)
         AS change_pct,
       toString(replaced.valid_from) AS previous_valid_from,
       toString(l.valid_from) AS valid_from
ORDER BY change_pct DESC, supplier_id, item_code
