// Question: Which products have a current offer from exactly one supplier?
//
// Parameters: none
//
// Owner query: it reads the confidential side.
//
// One row per product, with the one supplier it depends on. A product with
// no current offer at all is not returned: it has no supplier to depend on.

MATCH (s:Supplier)-[:PUBLISHES]->(:PriceList {is_current: true})
      -[:CONTAINS]->(:Offer)-[:IS_FOR]->(p:Product)
WITH p, collect(DISTINCT s) AS suppliers
WHERE size(suppliers) = 1
WITH p, suppliers[0] AS s
RETURN p.id AS product_id,
       p.name_lv AS name_lv,
       p.name_en AS name_en,
       s.id AS supplier_id,
       s.name AS supplier_name
ORDER BY product_id
