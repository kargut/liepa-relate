// Question: What is this product: its names, unit, pack size, retail price,
// stock status and category?
//
// Parameters:
//   $product_id  the product, such as P001
//
// Customer query: it reads the public side only.
//
// One row, or none when there is no product with this id. retail_price_eur
// is the price of one unit, VAT included. category_path lists the categories
// the product is in, from the top-level category down to its own. Each entry
// is a map with category_id, name_lv and name_en.
//
// The path starts at the product's own category and follows PART_OF up to
// the category that has no parent. *0.. includes the start, so a product
// that sits in a top-level category gets a path of one entry.

MATCH (p:Product {id: $product_id})-[:IN]->(own:Category)
MATCH path = (own)-[:PART_OF*0..]->(top:Category)
WHERE NOT EXISTS { (top)-[:PART_OF]->() }
RETURN p.id AS product_id,
       p.name_lv AS name_lv,
       p.name_en AS name_en,
       p.unit AS unit,
       p.pack_size AS pack_size,
       p.retail_price_eur AS retail_price_eur,
       p.in_stock AS in_stock,
       [c IN reverse(nodes(path)) |
         {category_id: c.id, name_lv: c.name_lv, name_en: c.name_en}] AS category_path
