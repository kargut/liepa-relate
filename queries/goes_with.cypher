// Question: What is normally used with this product?
//
// Parameters:
//   $product_id  the product, such as P001
//
// Customer query: it reads the public side only.
//
// USED_WITH has a direction: someone buying the product at the start also
// needs the product at the end. The query follows it forwards only.

MATCH (:Product {id: $product_id})-[r:USED_WITH]->(other:Product)
RETURN other.id AS product_id,
       other.name_lv AS name_lv,
       other.name_en AS name_en,
       other.unit AS unit,
       other.pack_size AS pack_size,
       other.retail_price_eur AS retail_price_eur,
       other.in_stock AS in_stock,
       r.note AS note
ORDER BY product_id
