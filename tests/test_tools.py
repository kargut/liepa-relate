"""The nine tools, called as a client calls them (Step 3.4).

Run from the repository root:

    python -m unittest discover tests

For each tool: a valid call returns what the CSV files under data/ give, an
error case returns an error result that says what was wrong and what to do
next, and every result fits the output schema of its tool.

What a test expects is calculated here from the files. No expected value is
copied from a run of the server.
"""

from __future__ import annotations

import math
import re
import unittest
from decimal import Decimal

from support import (
    ERROR_CASES, FILES, NO_STORE, ROLE_TOOLS, SIZED_JOB, UNSIZED_JOB, VALID_CALLS, ToolCase,
    call, half_up, listing, role_of, schema_problems, text_of)

from liepa_relate import server
from liepa_relate.text import fold

ALTERNATIVE_TO = "ALTERNATIVE_TO"
USED_WITH = "USED_WITH"


def ids(products: list[dict]) -> list[str]:
    return [product["product_id"] for product in products]


# --------------------------------------------------------------------------
# search_products
# --------------------------------------------------------------------------

def words_of(text: str) -> list[str]:
    """The words of a search text: folded, and cut at everything that is not
    a letter or a digit. A word counts once."""
    return list(dict.fromkeys(re.findall(r"[0-9a-z]+", fold(text))))


def matching(text: str) -> list[dict]:
    """The products a search must find, in the order it must give them. A
    product matches when its two names, folded, hold every word. Those where
    every word begins a word of the names come first, then by id."""
    words = words_of(text)
    found = []
    for row in FILES.products:
        names = fold(f"{row['name_lv']} {row['name_en']}")
        if all(word in names for word in words):
            begins = all(re.search(r"(?<![0-9a-z])" + word, names) for word in words)
            found.append((not begins, row["id"]))
    return [FILES.product_fields(product_id) for _, product_id in sorted(found)]


class SearchProducts(ToolCase):

    def test_finds_what_the_files_hold(self):
        searches = ("flīz", "skrūv", "ģipškarton", "karton", "deli", "flīž līm",
                    "Tile, adhesive!", "60x60", "paint 5", "white", "zzz")
        results = self.answers("search_products", [
            {"text": text, "limit": server.MAX_LIMIT} for text in searches])
        for text, result in zip(searches, results):
            with self.subTest(text=text):
                expected = matching(text)
                self.assertLessEqual(len(expected), server.MAX_LIMIT)
                self.assertEqual(result["products"], expected)
                self.assertEqual(result["count"], len(expected))
                self.assertEqual(result["searched_words"], words_of(text))
                self.assertFalse(result["more_available"])
        self.assertGreater(len(matching("flīz")), 1)

    def test_a_word_inside_a_compound_comes_after_a_word_that_begins_with_it(self):
        # skrūv begins "skrūve" and stands inside "kokskrūve".
        found = self.answer("search_products", text="skrūv", limit=server.MAX_LIMIT)
        names = [fold(product["name_lv"]) for product in found["products"]]
        begins = [bool(re.search(r"(?<![0-9a-z])skruv", name)) for name in names]
        self.assertIn(True, begins)
        self.assertIn(False, begins)
        self.assertEqual(begins, sorted(begins, reverse=True))

    def test_diacritics_and_capital_letters_make_no_difference(self):
        pairs = (("flīz", "fliz"), ("skrūv", "SKRUV"), ("ģipškarton", "gipskarton"),
                 ("Flīžu līme", "flizu lime"), ("šuvotājs", "suvotajs"))
        for typed, plain in pairs:
            with self.subTest(typed=typed, plain=plain):
                self.assertEqual(fold(typed), plain.lower())
                with_marks = self.answer("search_products", text=typed)
                without = self.answer("search_products", text=plain)
                self.assertGreater(with_marks["count"], 0)
                self.assertEqual(with_marks["products"], without["products"])

    def test_a_stem_finds_the_singular_and_the_plural(self):
        # The catalogue names a tile "flīze" and a tile adhesive "flīžu līme",
        # with the plural. The stem is in both.
        found = self.answer("search_products", text="flīz", limit=server.MAX_LIMIT)
        names = " | ".join(product["name_lv"].lower() for product in found["products"])
        self.assertRegex(names, r"\bflīze\b")
        self.assertRegex(names, r"\bflīžu\b")
        self.assertEqual(found["products"], matching("flīz"))

    def test_a_full_word_with_another_ending_finds_nothing_and_says_what_to_try(self):
        # "flīzes" is the plural a customer types. No name holds that form.
        found = self.answer("search_products", text="flīzes")
        self.assertEqual(matching("flīzes"), [])
        self.assertEqual((found["count"], found["products"]), (0, []))
        self.assertFalse(found["more_available"])
        self.assertIn("shorter stem", found["hint"])

    def test_a_list_cut_by_the_limit_says_so(self):
        expected = matching("tile")
        limit = 3
        self.assertGreater(len(expected), limit)
        found = self.answer("search_products", text="tile", limit=limit)
        self.assertEqual(found["products"], expected[:limit])
        self.assertEqual(found["count"], limit)
        self.assertTrue(found["more_available"])
        self.assertIn(f"the list was cut at {limit}", found["hint"])
        self.assertIn("Add a word to narrow the search", found["hint"])
        self.assertIn(f"at most {server.MAX_LIMIT}", found["hint"])

    def test_a_list_that_just_fits_the_limit_is_not_cut(self):
        expected = matching("tile")
        self.assertLessEqual(len(expected), server.MAX_LIMIT)
        found = self.answer("search_products", text="tile", limit=len(expected))
        self.assertEqual(found["products"], expected)
        self.assertFalse(found["more_available"])
        self.assertIsNone(found["hint"])

    def test_the_default_limit(self):
        expected = matching("tile")
        self.assertGreater(len(expected), server.DEFAULT_LIMIT)
        found = self.answer("search_products", text="tile")
        self.assertEqual(found["products"], expected[:server.DEFAULT_LIMIT])
        self.assertTrue(found["more_available"])

    def test_only_punctuation_is_an_error(self):
        for text in ("?!.", "  ", "", "(*) - [~]"):
            with self.subTest(text=text):
                message = self.refusal("search_products", text=text)
                self.assertIn("no letter and no digit", message)

    def test_punctuation_around_words_is_ignored(self):
        # The characters that a full-text search refuses, docs/relate-notes.md.
        found = self.answer("search_products", text='(tile) [adhesive] {25} "kg: -!~^*?')
        self.assertEqual(found["searched_words"], ["tile", "adhesive", "25", "kg"])
        self.assertEqual(found["products"], matching("tile adhesive 25 kg"))
        self.assertGreater(found["count"], 0)


# --------------------------------------------------------------------------
# get_product
# --------------------------------------------------------------------------

def category_path(product_id: str) -> list[dict]:
    """The categories of a product, from the top-level one down to its own."""
    category = {row["id"]: row for row in FILES.categories}
    path = []
    at = FILES.product[product_id]["category_id"]
    while at:
        path.append({"category_id": at, "name_lv": category[at]["name_lv"],
                     "name_en": category[at]["name_en"]})
        at = category[at]["parent_id"]
    return path[::-1]


class GetProduct(ToolCase):

    def test_every_product_is_as_the_catalogue_has_it(self):
        results = self.answers("get_product", [{"product_id": product_id}
                                               for product_id in FILES.product])
        for product_id, result in zip(FILES.product, results):
            with self.subTest(product_id=product_id):
                stock_note = result.pop("stock_note")
                self.assertEqual(result, {**FILES.product_fields(product_id),
                                          "category_path": category_path(product_id)})
                if result["in_stock"]:
                    self.assertIsNone(stock_note)
                else:
                    self.assertIn(f"Product {product_id} is out of stock", stock_note)
                    self.assertIn(f"Call alternatives with product_id {product_id}", stock_note)

    def test_the_catalogue_has_products_in_stock_and_out_of_stock(self):
        # Otherwise the test above would not see both kinds of stock_note.
        in_stock = {row["in_stock"] for row in FILES.products}
        self.assertEqual(in_stock, {"true", "false"})

    def test_a_category_path_runs_from_the_top_level_down(self):
        nested = next(row["id"] for row in FILES.products if len(category_path(row["id"])) > 1)
        path = self.answer("get_product", product_id=nested)["category_path"]
        parent = {row["id"]: row["parent_id"] for row in FILES.categories}
        self.assertEqual(parent[path[0]["category_id"]], "")
        self.assertEqual(path[-1]["category_id"], FILES.product[nested]["category_id"])
        for upper, lower in zip(path, path[1:]):
            self.assertEqual(parent[lower["category_id"]], upper["category_id"])

    def test_an_id_in_small_letters_or_with_spaces_is_understood(self):
        product_id = FILES.products[0]["id"]
        found = self.answer("get_product", product_id=f"  {product_id.lower()} ")
        self.assertEqual(found["product_id"], product_id)


# --------------------------------------------------------------------------
# alternatives and goes_with
# --------------------------------------------------------------------------

def related(product_id: str, note: str) -> dict:
    return {**FILES.product_fields(product_id), "note": note}


def alternatives_of(product_id: str) -> list[dict]:
    """A link of the files counts from both of its ends. Alternatives in
    stock come first, then by id."""
    found = []
    for link in FILES.links:
        if link["type"] == ALTERNATIVE_TO and product_id in (link["from_id"], link["to_id"]):
            other = link["to_id"] if link["from_id"] == product_id else link["from_id"]
            found.append(related(other, link["note"]))
    return sorted(found, key=lambda product: (not product["in_stock"], product["product_id"]))


def companions_of(product_id: str) -> list[dict]:
    """A link of the files counts from its start only. By id."""
    found = [related(link["to_id"], link["note"]) for link in FILES.links
             if link["type"] == USED_WITH and link["from_id"] == product_id]
    return sorted(found, key=lambda product: product["product_id"])


class Alternatives(ToolCase):

    def test_every_product_has_the_alternatives_of_the_files(self):
        results = self.answers("alternatives", [{"product_id": product_id}
                                                for product_id in FILES.product])
        for product_id, result in zip(FILES.product, results):
            with self.subTest(product_id=product_id):
                expected = alternatives_of(product_id)
                self.assertEqual(result, {"product": FILES.product_fields(product_id),
                                          "count": len(expected), "alternatives": expected})

    def test_a_pair_is_found_from_both_ends(self):
        pairs = [link for link in FILES.links if link["type"] == ALTERNATIVE_TO]
        self.assertTrue(pairs)
        forwards = self.answers("alternatives", [{"product_id": link["from_id"]}
                                                 for link in pairs])
        backwards = self.answers("alternatives", [{"product_id": link["to_id"]}
                                                  for link in pairs])
        for link, forward, backward in zip(pairs, forwards, backwards):
            with self.subTest(pair=f"{link['from_id']} {link['to_id']}"):
                self.assertIn(related(link["to_id"], link["note"]), forward["alternatives"])
                self.assertIn(related(link["from_id"], link["note"]), backward["alternatives"])

    def test_alternatives_in_stock_come_first(self):
        mixed = next((product_id for product_id in FILES.product
                      if len({a["in_stock"] for a in alternatives_of(product_id)}) == 2), None)
        if mixed is None:
            self.skipTest("no product has alternatives both in stock and out of stock")
        stock = [a["in_stock"] for a in self.answer("alternatives", product_id=mixed)
                 ["alternatives"]]
        self.assertEqual(stock, sorted(stock, reverse=True))

    def test_a_product_without_alternatives_gets_an_empty_list(self):
        alone = next(product_id for product_id in FILES.product
                     if not alternatives_of(product_id))
        found = self.answer("alternatives", product_id=alone)
        self.assertEqual((found["count"], found["alternatives"]), (0, []))


class GoesWith(ToolCase):

    def test_every_product_has_the_companions_of_the_files(self):
        results = self.answers("goes_with", [{"product_id": product_id}
                                             for product_id in FILES.product])
        for product_id, result in zip(FILES.product, results):
            with self.subTest(product_id=product_id):
                expected = companions_of(product_id)
                self.assertEqual(result, {"product": FILES.product_fields(product_id),
                                          "count": len(expected), "goes_with": expected})

    def test_it_follows_the_direction_only(self):
        used_with = {(link["from_id"], link["to_id"]) for link in FILES.links
                     if link["type"] == USED_WITH}
        one_way = sorted((start, end) for start, end in used_with
                         if (end, start) not in used_with)
        self.assertTrue(one_way)
        forwards = self.answers("goes_with", [{"product_id": start} for start, _ in one_way])
        backwards = self.answers("goes_with", [{"product_id": end} for _, end in one_way])
        for (start, end), forward, backward in zip(one_way, forwards, backwards):
            with self.subTest(link=f"{start} to {end}"):
                self.assertIn(end, ids(forward["goes_with"]))
                self.assertNotIn(start, ids(backward["goes_with"]))

    def test_an_alternative_is_not_a_companion(self):
        for link in FILES.links:
            if link["type"] == ALTERNATIVE_TO and not any(
                    {other["from_id"], other["to_id"]} == {link["from_id"], link["to_id"]}
                    for other in FILES.links if other["type"] == USED_WITH):
                found = self.answer("goes_with", product_id=link["from_id"])
                self.assertNotIn(link["to_id"], ids(found["goes_with"]))
                return
        self.skipTest("every pair of alternatives is also used together")


# --------------------------------------------------------------------------
# list_jobs and materials_for_job
# --------------------------------------------------------------------------

def job_fields(job_id: str) -> dict:
    row = FILES.job[job_id]
    return {"job_id": row["id"], "name_lv": row["name_lv"], "name_en": row["name_en"],
            "size_unit": row["size_unit"] or None, "description_en": row["description_en"]}


def lines_of(job_id: str, size) -> list[dict]:
    """The materials of a job at a size, by product id. What the job uses is
    its fixed part plus its part per unit of size. That is rounded up to
    whole units to buy, and a line costs those units at the retail price."""
    lines = []
    for need in sorted(FILES.needs, key=lambda row: row["product_id"]):
        if need["job_id"] != job_id:
            continue
        product = FILES.product_fields(need["product_id"])
        needed = (Decimal(need["quantity_fixed"])
                  + Decimal(need["quantity_per_size_unit"]) * Decimal(str(size)))
        quantity = math.ceil(needed)
        price = Decimal(FILES.product[need["product_id"]]["retail_price_eur"])
        lines.append({
            "product_id": product["product_id"],
            "name_lv": product["name_lv"],
            "name_en": product["name_en"],
            "quantity_needed": float(needed),
            "quantity": quantity,
            "unit": product["unit"],
            "pack_size": product["pack_size"],
            "retail_price_eur": product["retail_price_eur"],
            "line_cost_eur": half_up(quantity * price, 2),
            "in_stock": product["in_stock"],
            "note": need["note"],
        })
    return lines


def total_of(lines: list[dict]) -> float:
    return float(sum(Decimal(str(line["line_cost_eur"])) for line in lines))


class ListJobs(ToolCase):

    def test_it_lists_the_jobs_of_the_files(self):
        expected = [job_fields(job_id) for job_id in sorted(FILES.job)]
        self.assertEqual(self.answer("list_jobs"), {"count": len(expected), "jobs": expected})

    def test_the_files_have_jobs_with_a_size_and_without(self):
        units = {bool(row["size_unit"]) for row in FILES.jobs}
        self.assertEqual(units, {True, False})


class MaterialsForJob(ToolCase):

    def test_a_job_with_a_size_at_two_sizes(self):
        sized = [row["id"] for row in FILES.jobs if row["size_unit"]]
        asked = [{"job_id": job_id, "size": size} for job_id in sized for size in (6, 7.5)]
        for sent, result in zip(asked, self.answers("materials_for_job", asked)):
            with self.subTest(**sent):
                job = job_fields(sent["job_id"])
                lines = lines_of(sent["job_id"], sent["size"])
                self.assertTrue(lines)
                self.assertEqual(result, {
                    "job_id": job["job_id"], "name_lv": job["name_lv"],
                    "name_en": job["name_en"], "size": float(sent["size"]),
                    "size_unit": job["size_unit"], "size_note": None,
                    "count": len(lines), "total_cost_eur": total_of(lines), "lines": lines})

    def test_a_larger_size_needs_more(self):
        small, large = self.answers("materials_for_job", [
            {"job_id": SIZED_JOB, "size": 6}, {"job_id": SIZED_JOB, "size": 7.5}])
        self.assertGreater(large["total_cost_eur"], small["total_cost_eur"])
        for before, after in zip(small["lines"], large["lines"]):
            self.assertGreaterEqual(after["quantity"], before["quantity"])

    def test_the_total_is_the_sum_of_the_lines(self):
        asked = [{"job_id": job_id, "size": size} for job_id in FILES.job
                 for size in (1, 6, 7.5, 33.3)]
        for sent, result in zip(asked, self.answers("materials_for_job", asked)):
            with self.subTest(**sent):
                cents = sum(round(line["line_cost_eur"] * 100) for line in result["lines"])
                self.assertEqual(round(result["total_cost_eur"] * 100), cents)
                for line in result["lines"]:
                    self.assertEqual(
                        round(line["line_cost_eur"] * 100),
                        round(line["quantity"] * line["retail_price_eur"] * 100))
                    self.assertEqual(line["quantity"], math.ceil(line["quantity_needed"]))

    def test_a_job_without_a_size(self):
        job = job_fields(UNSIZED_JOB)
        lines = lines_of(UNSIZED_JOB, 0)
        expected = {"job_id": job["job_id"], "name_lv": job["name_lv"],
                    "name_en": job["name_en"], "size": None, "size_unit": None,
                    "count": len(lines), "total_cost_eur": total_of(lines), "lines": lines}

        without = self.answer("materials_for_job", job_id=UNSIZED_JOB)
        note = without.pop("size_note")
        self.assertEqual(without, expected)
        self.assertIn("This job has no size", note)
        self.assertNotIn("was not used", note)

        with_size = self.answer("materials_for_job", job_id=UNSIZED_JOB, size=12)
        note = with_size.pop("size_note")
        self.assertEqual(with_size, expected)
        self.assertIn("This job has no size", note)
        self.assertIn("The size that was given was not used", note)

    def test_a_job_id_in_small_letters_is_understood(self):
        found = self.answer("materials_for_job", job_id=SIZED_JOB.lower(), size=6)
        self.assertEqual(found["job_id"], SIZED_JOB)


# --------------------------------------------------------------------------
# compare_offers
# --------------------------------------------------------------------------

def offer_fields(offer, quantity) -> dict:
    """An offer as compare_offers returns it for a quantity."""
    wanted = Decimal(str(quantity))
    supplier = FILES.supplier[offer.supplier_id]
    return {
        "supplier_id": offer.supplier_id,
        "supplier_name": supplier["name"],
        "item_code": offer.item_code,
        "unit_price": float(offer.unit_price),
        "currency": supplier["currency"],
        "supplier_unit": offer.supplier_unit,
        "moq_product_units": float(offer.moq_product_units),
        "lead_time_days": offer.lead_time_days,
        "landed_cost_eur": float(offer.landed),
        "total_landed_cost_eur": half_up(wanted * offer.landed, 2),
        "orderable": offer.moq_product_units <= wanted,
    }


def assumptions_for(supplier_ids) -> list[dict]:
    return [{
        "supplier_id": supplier_id,
        "supplier_name": FILES.supplier[supplier_id]["name"],
        "currency": FILES.supplier[supplier_id]["currency"],
        "eur_per_currency_unit": float(FILES.rate(supplier_id)),
        "freight_pct": float(Decimal(FILES.supplier[supplier_id]["freight_pct"])),
        "duty_pct": float(FILES.assumptions["duty_pct"]),
    } for supplier_id in sorted(set(supplier_ids))]


def product_with_offers(count: int) -> str:
    """The first product of the catalogue with this many current offers."""
    for product_id in FILES.product:
        if len(FILES.offers_for(product_id)) == count:
            return product_id
    raise AssertionError(f"the files have no product with {count} current offers")


class CompareOffers(ToolCase):

    def compared(self, product_id: str, quantity) -> tuple[dict, list[dict]]:
        """The result of a call with its summary and assumptions taken out,
        after everything else was compared with the files. Also returns the
        offers the files give."""
        result = self.answer("compare_offers", product_id=product_id, quantity=quantity)
        offers = [offer_fields(offer, quantity) for offer in FILES.offers_for(product_id)]
        orderable = [offer for offer in offers if offer["orderable"]]
        expected = {
            "product": FILES.product_fields(product_id),
            "quantity": float(quantity),
            "count": len(offers),
            "orderable_count": len(orderable),
            "cheapest_orderable": orderable[0] if orderable else None,
            "smallest_moq_product_units": min(
                (offer["moq_product_units"] for offer in offers), default=None),
            "offers": offers,
        }
        self.assertEqual({key: result[key] for key in expected}, expected)
        self.assertEqual(result["assumptions"]["suppliers"],
                         assumptions_for(offer["supplier_id"] for offer in offers))
        self.assertIn("fixed demo values", result["assumptions"]["statement"])
        self.assertIn("not real", result["assumptions"]["statement"])
        return result, offers

    def test_a_product_with_four_offers(self):
        product_id = product_with_offers(4)
        # A quantity that reaches every minimum order.
        quantity = max(offer.moq_product_units for offer in FILES.offers_for(product_id))
        result, offers = self.compared(product_id, quantity)
        self.assertEqual(len({offer["supplier_id"] for offer in offers}), 4)
        self.assertEqual(result["orderable_count"], 4)
        costs = [offer["landed_cost_eur"] for offer in result["offers"]]
        self.assertEqual(costs, sorted(costs))
        self.assertIn("is offer 1 in the list", result["summary"])
        self.assertIn(f"from supplier {offers[0]['supplier_id']}:", result["summary"])
        self.assertIn(f"{offers[0]['total_landed_cost_eur']:.2f} EUR", result["summary"])
        self.assertNotIn("cannot be ordered", result["summary"])

    def test_a_product_with_one_offer(self):
        product_id = product_with_offers(1)
        quantity = FILES.offers_for(product_id)[0].moq_product_units
        result, offers = self.compared(product_id, quantity)
        self.assertEqual(result["cheapest_orderable"], offers[0])
        self.assertEqual(len(result["assumptions"]["suppliers"]), 1)
        self.assertIn("is offer 1 in the list", result["summary"])

    def test_a_product_with_no_offer_is_an_answer(self):
        result, offers = self.compared(product_with_offers(0), 10)
        self.assertEqual(offers, [])
        self.assertEqual(result["assumptions"]["suppliers"], [])
        self.assertIn("The shop has no supplier for this product", result["summary"])

    def test_a_quantity_below_every_minimum_order(self):
        for count in (4, 1):
            product_id = product_with_offers(count)
            with self.subTest(product_id=product_id):
                smallest = min(FILES.offers_for(product_id),
                               key=lambda offer: offer.moq_product_units)
                quantity = smallest.moq_product_units - 1
                self.assertGreater(quantity, 0)
                result, _ = self.compared(product_id, quantity)
                self.assertEqual(result["orderable_count"], 0)
                self.assertIsNone(result["cheapest_orderable"])
                self.assertTrue(all(not offer["orderable"] for offer in result["offers"]))
                self.assertIn(f"No offer can be ordered at a quantity of {quantity}",
                              result["summary"])
                self.assertIn(f"The smallest minimum order is {smallest.moq_product_units}, "
                              f"at supplier {smallest.supplier_id}.", result["summary"])

    def test_the_cheapest_offer_is_not_always_one_that_can_be_ordered(self):
        # A product whose cheapest offer has a higher minimum order than
        # another of its offers, asked at the minimum of that other one.
        for product_id in FILES.product:
            offers = FILES.offers_for(product_id)
            others = [offer.moq_product_units for offer in offers[1:]]
            if others and min(others) < offers[0].moq_product_units:
                quantity = min(others)
                break
        else:
            self.skipTest("the cheapest offer of every product has its lowest minimum order")
        result, expected = self.compared(product_id, quantity)
        place = next(at for at, offer in enumerate(expected, start=1) if offer["orderable"])
        self.assertGreater(place, 1)
        self.assertFalse(result["offers"][0]["orderable"])
        self.assertEqual(result["cheapest_orderable"], expected[place - 1])
        self.assertIn(f"is offer {place} in the list, from supplier "
                      f"{expected[place - 1]['supplier_id']}:", result["summary"])
        self.assertIn("cannot be ordered", result["summary"])

    def test_the_quantity_at_a_minimum_order_reaches_it(self):
        product_id = product_with_offers(1)
        offer = FILES.offers_for(product_id)[0]
        at, = self.compared(product_id, offer.moq_product_units)[0]["offers"]
        below, = self.compared(product_id, offer.moq_product_units - Decimal("0.5"))[0]["offers"]
        self.assertTrue(at["orderable"])
        self.assertFalse(below["orderable"])

    def test_every_product_at_one_quantity(self):
        asked = [{"product_id": product_id, "quantity": 500} for product_id in FILES.product]
        for sent, result in zip(asked, self.answers("compare_offers", asked)):
            with self.subTest(product_id=sent["product_id"]):
                self.assertEqual(result["offers"], [
                    offer_fields(offer, 500) for offer in FILES.offers_for(sent["product_id"])])


# --------------------------------------------------------------------------
# single_source_products and price_changes
# --------------------------------------------------------------------------

class SingleSourceProducts(ToolCase):

    def test_it_groups_the_products_with_one_supplier_by_supplier(self):
        suppliers_of: dict[str, set[str]] = {}
        for offer in FILES.offers:
            suppliers_of.setdefault(offer.product_id, set()).add(offer.supplier_id)
        only: dict[str, list[str]] = {}
        for product_id in sorted(suppliers_of):
            if len(suppliers_of[product_id]) == 1:
                supplier_id, = suppliers_of[product_id]
                only.setdefault(supplier_id, []).append(product_id)
        self.assertTrue(only)

        expected = [{
            "supplier_id": supplier_id,
            "supplier_name": FILES.supplier[supplier_id]["name"],
            "count": len(only[supplier_id]),
            "products": [{"product_id": product_id,
                          "name_lv": FILES.product[product_id]["name_lv"],
                          "name_en": FILES.product[product_id]["name_en"]}
                         for product_id in only[supplier_id]],
        } for supplier_id in sorted(only)]
        self.assertEqual(self.answer("single_source_products"), {
            "count": sum(len(products) for products in only.values()),
            "supplier_count": len(only), "suppliers": expected})

    def test_a_product_without_any_supplier_is_not_listed(self):
        nobody = [product_id for product_id in FILES.product
                  if not FILES.offers_for(product_id)]
        self.assertTrue(nobody)
        listed = {product["product_id"]
                  for supplier in self.answer("single_source_products")["suppliers"]
                  for product in supplier["products"]}
        self.assertFalse(listed & set(nobody))


def changes_of(supplier_id: str) -> list[dict]:
    """The price changes of one supplier, from its two lists: every item code
    that is on both, at another price."""
    supplier = FILES.supplier[supplier_id]
    previous_row, previous, current_row, current = FILES.price_lists(supplier_id)
    before = {line.item_code: line.price for line in previous.offers}
    changes = []
    for line in current.offers:
        old = before.get(line.item_code)
        if old is None or old == line.price:
            continue
        product_id = FILES.mapped[(supplier_id, line.item_code)]["product_id"]
        changes.append({
            "supplier_id": supplier_id,
            "supplier_name": supplier["name"],
            "item_code": line.item_code,
            "product_id": product_id,
            "name_en": FILES.product[product_id]["name_en"],
            "previous_unit_price": float(old),
            "unit_price": float(line.price),
            "currency": supplier["currency"],
            "change_pct": half_up((line.price - old) / old * 100, 2),
            "previous_valid_from": previous_row["valid_from"],
            "valid_from": current_row["valid_from"],
        })
    return changes


class PriceChanges(ToolCase):

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.by_supplier = {supplier_id: changes_of(supplier_id)
                           for supplier_id in FILES.supplier}

    def test_it_lists_the_changes_between_the_two_lists_of_each_supplier(self):
        expected = sorted(
            (change for changes in self.by_supplier.values() for change in changes),
            key=lambda change: (-change["change_pct"], change["supplier_id"],
                                change["item_code"]))
        rises = sum(1 for change in expected if change["change_pct"] > 0)
        self.assertTrue(0 < rises < len(expected))
        self.assertEqual(self.answer("price_changes"), {
            "count": len(expected), "rise_count": rises,
            "cut_count": len(expected) - rises, "changes": expected})

    def test_the_count_of_each_supplier(self):
        found = self.answer("price_changes")["changes"]
        for supplier_id, changes in self.by_supplier.items():
            with self.subTest(supplier_id=supplier_id):
                self.assertTrue(changes)
                self.assertEqual(
                    sum(1 for change in found if change["supplier_id"] == supplier_id),
                    len(changes))

    def test_a_new_or_dropped_item_is_not_a_change(self):
        found = {(change["supplier_id"], change["item_code"])
                 for change in self.answer("price_changes")["changes"]}
        one_list_only = set()
        for supplier_id in FILES.supplier:
            _, previous, _, current = FILES.price_lists(supplier_id)
            before = {line.item_code for line in previous.offers}
            now = {line.item_code for line in current.offers}
            one_list_only |= {(supplier_id, code) for code in before ^ now}
        self.assertTrue(one_list_only)
        self.assertFalse(found & one_list_only)

    def test_the_largest_rise_comes_first_and_the_largest_cut_last(self):
        changes = [change["change_pct"] for change in self.answer("price_changes")["changes"]]
        self.assertEqual(changes, sorted(changes, reverse=True))
        self.assertGreater(changes[0], 0)
        self.assertLess(changes[-1], 0)


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

class Errors(ToolCase):

    def test_each_error_case_says_what_was_wrong_and_what_to_do_next(self):
        for tool, arguments, parts in ERROR_CASES:
            with self.subTest(tool=tool, **arguments):
                message = self.refusal(tool, **arguments)
                for part in parts:
                    self.assertIn(part, message)

    def test_every_tool_with_an_error_case_of_the_steps_has_one_here(self):
        with_arguments = {tool for tool, arguments in VALID_CALLS.items() if arguments}
        self.assertEqual({tool for tool, _, _ in ERROR_CASES}, with_arguments)

    def test_a_store_that_cannot_be_opened_gives_a_message_that_names_nothing(self):
        self.assertFalse(NO_STORE.exists())
        self.assertEqual(set(VALID_CALLS), set(ROLE_TOOLS[server.OWNER]))
        for tool, arguments in VALID_CALLS.items():
            with self.subTest(tool=tool):
                result = call(tool, arguments, store=NO_STORE)
                self.assertTrue(result.is_error)
                self.assertIsNone(result.structured_content)
                failure = (server.INTERNAL_FAILURE if role_of(tool) == server.PUBLIC
                           else server.OWNER_INTERNAL_FAILURE)
                self.assertEqual(text_of(result), f"Error executing tool {tool}: {failure}")
        self.assertFalse(NO_STORE.exists())

    def test_a_wrong_argument_is_refused_before_the_store_is_opened(self):
        # On a store that cannot be opened, a call with a wrong argument still
        # gets the message about the argument. Left out are the cases that
        # are known only once the store was read: an id that is not there,
        # and the size of a job, which depends on the job.
        for tool, arguments, parts in ERROR_CASES:
            if "There is no" in parts[0] or arguments.get("job_id") == SIZED_JOB:
                continue
            with self.subTest(tool=tool, **arguments):
                message = text_of(call(tool, arguments, store=NO_STORE))
                self.assertIn(parts[0], message)


# --------------------------------------------------------------------------
# The check against the output schema
# --------------------------------------------------------------------------

class OutputSchema(ToolCase):
    """ToolCase.answers checks every result in this file against the output
    schema of its tool. These tests show that the check can fail."""

    def test_every_tool_has_a_valid_call_that_fits_its_schema(self):
        for tool, arguments in VALID_CALLS.items():
            with self.subTest(tool=tool):
                self.assertIsNotNone(listing(role_of(tool))[tool].output_schema)
                self.answer(tool, **arguments)

    def test_a_result_that_does_not_fit_is_noticed(self):
        good = self.answer("get_product", product_id=FILES.products[0]["id"])
        self.assertEqual(schema_problems("get_product", good), [])

        missing = {key: value for key, value in good.items() if key != "retail_price_eur"}
        wrong_type = {**good, "retail_price_eur": "18.90"}
        extra = {**good, "landed_cost_eur": 1.0}
        nested = {**good, "category_path": [{"category_id": "C01"}]}
        for what, broken in (("a missing field", missing), ("a wrong type", wrong_type),
                             ("a field the schema does not name", extra),
                             ("a missing field in a list", nested)):
            with self.subTest(what=what):
                self.assertTrue(schema_problems("get_product", broken))


if __name__ == "__main__":
    unittest.main()
