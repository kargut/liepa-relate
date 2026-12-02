// Question: What does this job need at this size, in what quantity rounded
// up to whole product units, at what retail cost per line?
//
// Parameters:
//   $job_id  the job, such as J01
//   $size    the size of the job in its size_unit, such as 6 for 6 m2
//
// Customer query: it reads the public side only.
//
// One row per product the job needs. quantity_needed is what the job uses,
// quantity is that rounded up to whole product units, and line_cost_eur is
// quantity times the retail price, VAT included. The caller adds up the
// total. A job without a size_unit needs the same at every size: pass any
// number.
//
// quantity_needed is rounded to eight decimals before it is rounded up. In
// floats 1.1 * 50 is 55.00000000000001, which alone would round up to 56
// units where 55 are enough.

MATCH (:Job {id: $job_id})-[n:NEEDS]->(p:Product)
WITH p, n, round(n.quantity_fixed + n.quantity_per_size_unit * $size, 8) AS quantity_needed
WITH p, n, quantity_needed, toInteger(ceil(quantity_needed)) AS quantity
RETURN p.id AS product_id,
       p.name_lv AS name_lv,
       p.name_en AS name_en,
       quantity_needed,
       quantity,
       p.unit AS unit,
       p.pack_size AS pack_size,
       p.retail_price_eur AS retail_price_eur,
       round(quantity * p.retail_price_eur, 2) AS line_cost_eur,
       p.in_stock AS in_stock,
       n.note AS note
ORDER BY product_id
