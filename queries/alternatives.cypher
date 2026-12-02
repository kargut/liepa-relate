// Question: What can replace this product, and is each alternative in stock?
//
// Parameters:
//   $product_id  the product, such as P002
//
// Customer query: it reads the public side only.
//
// ALTERNATIVE_TO is stored once per pair, so it is matched without a
// direction. Alternatives that are in stock come first.

MATCH (:Product {id: $product_id})-[r:ALTERNATIVE_TO]-(alt:Product)
RETURN alt.id AS product_id,
       alt.name_lv AS name_lv,
       alt.name_en AS name_en,
       alt.unit AS unit,
       alt.pack_size AS pack_size,
       alt.retail_price_eur AS retail_price_eur,
       alt.in_stock AS in_stock,
       r.note AS note
ORDER BY in_stock DESC, product_id
