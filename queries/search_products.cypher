// Question: Which products match this search text?
//
// Parameters:
//   $text   the search words, folded with liepa_relate.text.fold and
//           separated by spaces. Each word is a stem, such as fliz
//   $limit  the largest number of products to return
//
// Customer query: it reads the public side only.
//
// A product matches when its Latvian and English names together contain
// every search word, also in the middle of a word: skruv finds kokskruve.
// starts_word is true when every search word begins a word of a name.
// Those products come first.
//
// Relate has no analyzer that stems Latvian, so the search works in two
// steps, as docs/relate-notes.md found:
// 1. The full-text index product_name removes diacritics, and a * after a
//    word makes it a prefix. It finds the products where every search word
//    begins a word. A prefix search gives every hit the same score, so the
//    score is not used.
// 2. search_text holds the folded names. CONTAINS on it also finds a word
//    inside a compound, which the index cannot do.
//
// The text needs at least one word. A word may hold letters and digits only:
// the caller removes the characters that the full-text search refuses, which
// docs/relate-notes.md lists. The LIMIT inside SEARCH is required by Relate.
// It is a bound far above the size of the catalogue, not a page size.

WITH [word IN split($text, ' ') WHERE word <> '' | word + '*'] AS prefixes
WITH reduce(query = '', prefix IN prefixes |
       CASE WHEN query = '' THEN prefix ELSE query + ' AND ' + prefix END) AS query
MATCH (hit:Product)
  SEARCH hit IN (FULLTEXT INDEX product_name FOR query LIMIT 10000)
WITH collect(hit.id) AS word_starts
MATCH (p:Product)
WHERE all(word IN split($text, ' ') WHERE p.search_text CONTAINS word)
RETURN p.id AS product_id,
       p.name_lv AS name_lv,
       p.name_en AS name_en,
       p.unit AS unit,
       p.pack_size AS pack_size,
       p.retail_price_eur AS retail_price_eur,
       p.in_stock AS in_stock,
       p.id IN word_starts AS starts_word
ORDER BY starts_word DESC, product_id
LIMIT $limit
